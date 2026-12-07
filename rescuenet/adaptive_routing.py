"""
RescueNet 2.0 - Adaptive Routing Controller Subsystem.

Provides:
  * Dynamic network condition analysis (connectivity, density, failures, mobility, urgency).
  * Strategy selection among:
      - 'aodv'  : On-demand reactive routing (optimal for stable, connected topologies)
      - 'flood' : Controlled flooding (optimal for high mobility/rapid churn or small networks)
      - 'scf'   : Store-Carry-Forward (optimal for partitioned, disconnected networks)
  * Manual override or 'auto' mode.
  * Human-readable explanation / rationale for protocol selection.
"""
from typing import Dict, List, Tuple


class AdaptiveRoutingController:
    VALID_PROTOCOLS = ("auto", "aodv", "flood", "scf")

    def __init__(self, mode: str = "auto"):
        self.mode = mode if mode in self.VALID_PROTOCOLS else "auto"
        self.active_protocol = "aodv"
        self.selection_reason = "Initial state: AODV default for connected topology"
        self.eval_interval = 5  # Re-evaluate every 5 ticks
        self.last_eval_tick = -1

    def set_mode(self, mode: str):
        if mode in self.VALID_PROTOCOLS:
            self.mode = mode

    def analyze_network(self, net) -> dict:
        """Computes key topological and operational indicators for routing selection."""
        alive_nodes = [n for n in net.nodes.values() if n.alive]
        total_nodes = len(net.nodes)
        alive_count = len(alive_nodes)

        if alive_count == 0:
            return {
                "alive_ratio": 0.0,
                "components": 0,
                "is_connected": False,
                "avg_degree": 0.0,
                "mobility": net.mobility,
                "articulation_points": [],
                "avg_battery": 0.0,
            }

        alive_ratio = alive_count / total_nodes

        # Connected components via BFS & adjacency cache for Tarjan articulation points
        visited = set()
        components = 0
        alive_ids = {n.id for n in alive_nodes}
        adj = {nid: [nb for nb in net.neighbors(nid) if nb in alive_ids] for nid in alive_ids}
        total_degrees = sum(len(nbs) for nbs in adj.values())

        for nid in alive_ids:
            if nid not in visited:
                components += 1
                queue = [nid]
                visited.add(nid)
                while queue:
                    cur = queue.pop(0)
                    for nb in adj[cur]:
                        if nb not in visited:
                            visited.add(nb)
                            queue.append(nb)

        # Tarjan's algorithm to detect critical bridge nodes (articulation points)
        disc = {}
        low = {}
        ap_set = set()
        timer = [0]

        def dfs_ap(u: int, parent: int):
            disc[u] = low[u] = timer[0]
            timer[0] += 1
            children = 0
            for v in adj[u]:
                if v not in disc:
                    children += 1
                    dfs_ap(v, u)
                    low[u] = min(low[u], low[v])
                    if parent != -1 and low[v] >= disc[u]:
                        ap_set.add(u)
                elif v != parent:
                    low[u] = min(low[u], disc[v])
            if parent == -1 and children > 1:
                ap_set.add(u)

        for nid in alive_ids:
            if nid not in disc:
                dfs_ap(nid, -1)

        avg_degree = (total_degrees / alive_count) if alive_count > 0 else 0.0
        is_connected = (components == 1)
        avg_battery = net.energy_mgr.summary(total_nodes)["avg_battery"] if hasattr(net, "energy_mgr") else 100.0

        return {
            "alive_ratio": alive_ratio,
            "components": components,
            "is_connected": is_connected,
            "avg_degree": round(avg_degree, 2),
            "mobility": net.mobility,
            "articulation_points": sorted(ap_set),
            "avg_battery": avg_battery,
        }

    def evaluate(self, net) -> Tuple[str, str]:
        """
        Determines the optimal protocol based on network conditions if mode == 'auto',
        or returns the configured override.
        """
        if self.mode != "auto":
            self.active_protocol = self.mode
            self.selection_reason = f"Manual override active: '{self.mode}' protocol enforced by operator"
            return self.active_protocol, self.selection_reason

        metrics = self.analyze_network(net)

        # 1. Disconnected / Partitioned network -> Store-Carry-Forward
        if metrics["components"] > 1 or not metrics["is_connected"]:
            self.active_protocol = "scf"
            self.selection_reason = (
                f"Store-Carry-Forward selected: network is partitioned into {metrics['components']} "
                f"isolated components (end-to-end paths broken, DTN buffering required)."
            )
            return self.active_protocol, self.selection_reason

        # 2. High mobility or rapid topology churn -> Controlled Flooding
        if metrics["mobility"] >= 2.0 or (metrics["mobility"] > 1.0 and metrics["avg_degree"] < 2.5):
            self.active_protocol = "flood"
            self.selection_reason = (
                f"Flooding selected: high mobility ({metrics['mobility']:.1f}) creates rapid link breakage "
                f"that invalidates on-demand routes."
            )
            return self.active_protocol, self.selection_reason

        # 3. Dense or sparse failure scenarios
        if metrics["alive_ratio"] < 0.65:
            self.active_protocol = "flood"
            self.selection_reason = (
                f"Flooding selected: high node failure rate ({(1.0 - metrics['alive_ratio'])*100:.0f}% down) "
                f"requires robust multi-path delivery."
            )
            return self.active_protocol, self.selection_reason

        # 4. Standard stable connected topology -> AODV
        self.active_protocol = "aodv"
        self.selection_reason = (
            f"AODV selected: stable connected mesh ({metrics['alive_ratio']*100:.0f}% nodes alive, "
            f"density {metrics['avg_degree']} links/node, low mobility)."
        )
        return self.active_protocol, self.selection_reason

    def update_tick(self, net) -> str:
        """Called periodically during simulation stepping."""
        if net.tick - self.last_eval_tick >= self.eval_interval:
            self.last_eval_tick = net.tick
            self.evaluate(net)
        return self.active_protocol

