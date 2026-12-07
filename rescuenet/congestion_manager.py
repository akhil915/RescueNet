"""
RescueNet 2.0 - Network Congestion Detection and Starvation Prevention Subsystem.

Provides:
  * Queue occupancy tracking and threshold-based congestion classification (NORMAL, ELEVATED, CONGESTED).
  * Packet waiting-time tracking per node.
  * Starvation prevention: Priority aging mechanism boosts long-waiting lower-priority packets
    to prevent indefinite queue stalling while ensuring life-critical SOS packets retain emergency override.
  * Congestion-aware route penalties and deflection warnings.
"""
from typing import Dict, List, Optional, Tuple


class CongestionLevel:
    NORMAL = "NORMAL"
    ELEVATED = "ELEVATED"
    CONGESTED = "CONGESTED"


class CongestionManager:
    def __init__(
        self,
        warning_threshold: float = 0.50,    # 50% queue capacity -> ELEVATED
        critical_threshold: float = 0.75,   # 75% queue capacity -> CONGESTED
        starvation_ticks: int = 12,         # Wait ticks after which priority is aged/boosted
    ):
        self.warning_threshold = warning_threshold
        self.critical_threshold = critical_threshold
        self.starvation_ticks = starvation_ticks
        self.node_wait_times: Dict[int, List[float]] = {}
        self.congested_nodes: set = set()
        self.elevated_nodes: set = set()
        self.current_level = CongestionLevel.NORMAL
        self.total_dropped_overflow = 0

    def record_drop(self, reason: str):
        if reason == "queue_overflow":
            self.total_dropped_overflow += 1

    def assess_node(self, node_id: int, queue_len: int, queue_limit: int, avg_wait: float) -> str:
        ratio = queue_len / max(1, queue_limit)
        if ratio >= self.critical_threshold or avg_wait >= 15.0:
            return CongestionLevel.CONGESTED
        elif ratio >= self.warning_threshold or avg_wait >= 6.0:
            return CongestionLevel.ELEVATED
        return CongestionLevel.NORMAL

    def compute_scheduling_key(
        self,
        pkt_priority: int,
        enqueued_tick: int,
        current_tick: int,
        is_control: bool = False,
    ) -> float:
        """
        Calculates queue priority key with starvation prevention.
        Lower numerical value = transmitted first.
        - Control packets always have key -1.0 (top priority).
        - SOS messages have priority 0 (always ahead of normal messages).
        - Non-SOS messages have priority 1..5. If they have waited > starvation_ticks,
          their key is boosted (reduced) by aging to prevent permanent starvation,
          without superseding SOS (aging never drops below 0.1).
        """
        if is_control:
            return -1.0

        if pkt_priority == 0:
            return 0.0  # SOS always has absolute priority

        wait_time = max(0, current_tick - enqueued_tick)
        effective_priority = float(pkt_priority)

        if wait_time > self.starvation_ticks:
            # Aging formula: reduce key gradually up to 0.1 to avoid starving
            age_reduction = min(effective_priority - 0.1, (wait_time - self.starvation_ticks) * 0.15)
            effective_priority -= age_reduction

        return effective_priority

    def update_tick(self, net):
        """Inspects all active nodes, calculates waiting times, and updates network congestion state."""
        self.congested_nodes.clear()
        self.elevated_nodes.clear()

        all_waits = []
        max_q = 0

        for node in net.nodes.values():
            if not node.alive:
                continue

            q_len = len(node.queue)
            max_q = max(max_q, q_len)

            # Node queue elements: (key, seq, pkt, enqueued_tick)
            waits = []
            for item in node.queue:
                # Support 3-tuple (key, seq, pkt) or 4-tuple (key, seq, pkt, enqueued_tick)
                if len(item) >= 4:
                    waits.append(max(0, net.tick - item[3]))
                else:
                    waits.append(max(0, net.tick - item[2].created))

            avg_w = sum(waits) / len(waits) if waits else 0.0
            all_waits.extend(waits)
            self.node_wait_times[node.id] = waits

            level = self.assess_node(node.id, q_len, net.queue_limit, avg_w)
            if level == CongestionLevel.CONGESTED:
                self.congested_nodes.add(node.id)
            elif level == CongestionLevel.ELEVATED:
                self.elevated_nodes.add(node.id)

        # Global status
        if len(self.congested_nodes) >= 2 or (len(self.congested_nodes) >= 1 and len(net.nodes) <= 15):
            self.current_level = CongestionLevel.CONGESTED
        elif self.congested_nodes or self.elevated_nodes:
            self.current_level = CongestionLevel.ELEVATED
        else:
            self.current_level = CongestionLevel.NORMAL

    def summary(self, net) -> dict:
        total_waiting = sum(len(w) for w in self.node_wait_times.values())
        all_waits = [t for w in self.node_wait_times.values() for t in w]
        avg_wait = round(sum(all_waits) / len(all_waits), 2) if all_waits else 0.0
        max_queue = max((len(n.queue) for n in net.nodes.values() if n.alive), default=0)

        return {
            "congestion_level": self.current_level,
            "congested_nodes": list(self.congested_nodes),
            "elevated_nodes": list(self.elevated_nodes),
            "congested_count": len(self.congested_nodes),
            "max_queue_length": max_queue,
            "avg_wait_ticks": avg_wait,
            "total_dropped_overflow": self.total_dropped_overflow,
        }

