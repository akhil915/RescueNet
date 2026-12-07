"""
RescueNet 2.0 - Energy Management and Energy-Aware Routing Subsystem.

Provides:
  * Battery state tracking for all nodes (0.0% to 100.0%).
  * Configurable consumption for transmission (Tx), reception (Rx), and forwarding.
  * Node depletion and automatic deactivation upon battery exhaustion.
  * Node battery recharging for disaster recovery scenarios.
  * Energy-aware route cost evaluation balancing hop count, residual energy, and congestion.
  * Network lifetime metrics (ticks until first node death, mean energy, depletion count).
"""
from typing import Dict, List, Optional, Tuple


class EnergyManager:
    def __init__(
        self,
        tx_cost: float = 0.15,     # Battery % consumed per transmission
        rx_cost: float = 0.05,     # Battery % consumed per reception
        fwd_cost: float = 0.08,    # Battery % consumed per forwarding hop
        critical_threshold: float = 20.0,  # Below this, node is critically low
        energy_aware: bool = True,
    ):
        self.tx_cost = tx_cost
        self.rx_cost = rx_cost
        self.fwd_cost = fwd_cost
        self.critical_threshold = critical_threshold
        self.energy_aware = energy_aware
        self.batteries: Dict[int, float] = {}
        self.depleted_nodes: set = set()
        self.first_depletion_tick: Optional[int] = None
        self.total_tx_energy = 0.0
        self.total_rx_energy = 0.0

    def init_node(self, node_id: int, initial_battery: float = 100.0):
        self.batteries[node_id] = max(0.0, min(100.0, initial_battery))

    def reset(self, node_ids: List[int], initial_battery: float = 100.0):
        self.batteries = {nid: initial_battery for nid in node_ids}
        self.depleted_nodes.clear()
        self.first_depletion_tick = None
        self.total_tx_energy = 0.0
        self.total_rx_energy = 0.0

    def get_battery(self, node_id: int) -> float:
        return self.batteries.get(node_id, 100.0)

    def is_critical(self, node_id: int) -> bool:
        return self.get_battery(node_id) < self.critical_threshold

    def is_depleted(self, node_id: int) -> bool:
        return self.get_battery(node_id) <= 0.0

    def consume_tx(self, node_id: int, net, is_ctrl: bool = False) -> bool:
        """Consumes energy for packet transmission. Returns True if node remains alive."""
        cost = self.tx_cost * (0.6 if is_ctrl else 1.0)
        return self._consume(node_id, cost, net, is_tx=True)

    def consume_rx(self, node_id: int, net, is_ctrl: bool = False) -> bool:
        """Consumes energy for packet reception. Returns True if node remains alive."""
        cost = self.rx_cost * (0.6 if is_ctrl else 1.0)
        return self._consume(node_id, cost, net, is_tx=False)

    def consume_fwd(self, node_id: int, net) -> bool:
        """Consumes energy for packet forwarding processing."""
        return self._consume(node_id, self.fwd_cost, net, is_tx=False)

    def _consume(self, node_id: int, amount: float, net, is_tx: bool = True) -> bool:
        cur = self.batteries.get(node_id, 100.0)
        new_val = max(0.0, cur - amount)
        self.batteries[node_id] = new_val
        if is_tx:
            self.total_tx_energy += amount
        else:
            self.total_rx_energy += amount

        if new_val <= 0.0 and node_id not in self.depleted_nodes:
            self.depleted_nodes.add(node_id)
            if self.first_depletion_tick is None:
                self.first_depletion_tick = net.tick
            node = net.nodes.get(node_id)
            if node and node.alive:
                net.log(f"Node {node_id} BATTERY DEPLETED (0.0%). Marking inactive.")
                net.kill(node_id)
            return False
        return True

    def set_battery(self, node_id: int, level: float):
        """Sets a node's residual battery percentage explicitly (0.0 to 100.0)."""
        self.batteries[node_id] = max(0.0, min(100.0, float(level)))
        if self.batteries[node_id] > 0.0:
            self.depleted_nodes.discard(node_id)

    def recharge(self, node_id: int, amount: float = 100.0, net=None):
        """Recharges a single node's battery and revives it if previously depleted."""
        self.batteries[node_id] = min(100.0, self.batteries.get(node_id, 0.0) + amount)
        if self.batteries[node_id] > 0.0 and node_id in self.depleted_nodes:
            self.depleted_nodes.remove(node_id)
            if net and not net.nodes[node_id].alive:
                net.revive(node_id)
                net.log(f"Node {node_id} RECHARGED ({self.batteries[node_id]:.1f}%) and revived.")

    def recharge_all(self, amount: float = 100.0, net=None):
        for nid in list(self.batteries.keys()):
            self.recharge(nid, amount, net)

    def route_cost(self, path: List[int], net) -> float:
        """
        Energy-Aware Route Cost Function:
          Hop count + battery penalty + critical battery cliff + queue load.
          Avoids nodes with low residual battery whenever alternative paths exist.
        """
        if not path:
            return float("inf")

        cost = float(len(path) - 1)  # Base hop count
        if not self.energy_aware:
            return cost

        for nid in path:
            batt = self.get_battery(nid)
            # Energy cost penalty: inverse of battery percentage
            cost += 20.0 / max(batt, 1.0)
            # Critical threshold cliff penalty
            if batt < self.critical_threshold:
                cost += 50.0 + (self.critical_threshold - batt) * 3.0
            # Queue penalty from node
            node = net.nodes.get(nid)
            if node:
                cost += len(node.queue) * 0.4

        return cost

    def summary(self, total_nodes: int) -> dict:
        batts = list(self.batteries.values())
        avg_batt = round(sum(batts) / len(batts), 2) if batts else 0.0
        min_batt = round(min(batts), 2) if batts else 0.0
        low_count = sum(1 for b in batts if b < self.critical_threshold)

        return {
            "avg_battery": avg_batt,
            "min_battery": min_batt,
            "depleted_nodes": len(self.depleted_nodes),
            "low_battery_nodes": low_count,
            "first_depletion_tick": self.first_depletion_tick,
            "total_energy_consumed": round(self.total_tx_energy + self.total_rx_energy, 2),
            "energy_aware_enabled": self.energy_aware,
        }

