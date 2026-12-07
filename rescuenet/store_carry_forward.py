"""
RescueNet 2.0 - Delay-Tolerant Networking (DTN) Store-Carry-Forward Subsystem.

Provides:
  * Per-node DTN message buffers with configurable capacities.
  * Temporary storage of messages when destination is unreachable (partitioned networks).
  * Opportunistic forwarding upon link/neighbor encounter.
  * Loop prevention using visited node tracking and hop limits.
  * Priority-aware buffer eviction (SOS messages preserved over lower priority).
  * TTL-based bundle expiration.
  * Delivery and custody clearance upon reaching destination.
"""
from typing import Dict, List, Optional, Set, Tuple


class DTNBundle:
    def __init__(
        self,
        bundle_id: str,
        src: int,
        dst: int,
        priority: int = 2,
        created_tick: int = 0,
        ttl: int = 60,
        payload: Optional[dict] = None,
        max_copies: int = 4,
    ):
        self.bundle_id = bundle_id
        self.src = src
        self.dst = dst
        self.priority = priority
        self.created_tick = created_tick
        self.ttl = ttl
        self.payload = payload or {}
        self.max_copies = max_copies
        self.copies_made = 1
        self.hops = 0
        self.visited: Set[int] = {src}
        self.path: List[int] = [src]

    def clone(self) -> "DTNBundle":
        b = DTNBundle(
            bundle_id=self.bundle_id,
            src=self.src,
            dst=self.dst,
            priority=self.priority,
            created_tick=self.created_tick,
            ttl=self.ttl,
            payload=dict(self.payload),
            max_copies=self.max_copies,
        )
        b.copies_made = self.copies_made
        b.hops = self.hops
        b.visited = set(self.visited)
        b.path = list(self.path)
        return b


class DTNNodeBuffer:
    def __init__(self, node_id: int, capacity: int = 20):
        self.node_id = node_id
        self.capacity = capacity
        self.bundles: Dict[str, DTNBundle] = {}

    def is_full(self) -> bool:
        return len(self.bundles) >= self.capacity

    def add(self, bundle: DTNBundle, tick: int) -> Tuple[bool, Optional[str]]:
        """
        Attempts to add bundle. If full, evicts lowest priority packet.
        SOS (priority 0) has absolute protection over higher numerical priorities.
        Returns (success, evicted_bundle_id).
        """
        if bundle.bundle_id in self.bundles:
            return False, None

        if len(self.bundles) >= self.capacity:
            # Find worst candidate to evict: highest priority integer (lowest urgency),
            # then oldest created tick
            candidates = list(self.bundles.values())
            # Candidate with highest priority value (0 is SOS, 1 is MEDICAL, 2+ is INFO)
            worst = max(candidates, key=lambda b: (b.priority, tick - b.created_tick))
            if bundle.priority < worst.priority or (
                bundle.priority == worst.priority and bundle.created_tick > worst.created_tick
            ):
                evicted_id = worst.bundle_id
                del self.bundles[evicted_id]
                self.bundles[bundle.bundle_id] = bundle
                return True, evicted_id
            else:
                return False, None

        self.bundles[bundle.bundle_id] = bundle
        return True, None

    def remove(self, bundle_id: str) -> Optional[DTNBundle]:
        return self.bundles.pop(bundle_id, None)

    def purge_expired(self, tick: int) -> List[str]:
        expired = [
            bid for bid, b in self.bundles.items()
            if tick - b.created_tick >= b.ttl
        ]
        for bid in expired:
            del self.bundles[bid]
        return expired


class StoreCarryForwardEngine:
    """Coordinates DTN Store-Carry-Forward operations across the network."""

    def __init__(self, default_capacity: int = 20, default_ttl: int = 60, max_copies: int = 4):
        self.default_capacity = default_capacity
        self.default_ttl = default_ttl
        self.max_copies = max_copies
        self.buffers: Dict[int, DTNNodeBuffer] = {}
        self.delivered_bundles: Set[str] = set()

        # Metrics
        self.total_buffered = 0
        self.total_forwarded = 0
        self.total_delivered = 0
        self.total_expired = 0
        self.total_overflow_drops = 0

    def init_node(self, node_id: int, capacity: Optional[int] = None):
        cap = capacity if capacity is not None else self.default_capacity
        self.buffers[node_id] = DTNNodeBuffer(node_id, cap)

    def clear(self):
        self.buffers.clear()
        self.delivered_bundles.clear()
        self.total_buffered = 0
        self.total_forwarded = 0
        self.total_delivered = 0
        self.total_expired = 0
        self.total_overflow_drops = 0

    def store_bundle(
        self,
        node_id: int,
        bundle_id: str,
        src: int,
        dst: int,
        priority: int,
        tick: int,
        payload: Optional[dict] = None,
        ttl: Optional[int] = None,
    ) -> bool:
        if bundle_id in self.delivered_bundles:
            return False

        buf = self.buffers.setdefault(node_id, DTNNodeBuffer(node_id, self.default_capacity))
        bundle = DTNBundle(
            bundle_id=bundle_id,
            src=src,
            dst=dst,
            priority=priority,
            created_tick=tick,
            ttl=ttl if ttl is not None else self.default_ttl,
            payload=payload,
            max_copies=self.max_copies,
        )
        ok, evicted = buf.add(bundle, tick)
        if ok:
            self.total_buffered += 1
            if evicted:
                self.total_overflow_drops += 1
            return True
        else:
            self.total_overflow_drops += 1
            return False

    def on_encounter_step(self, net) -> List[dict]:
        """
        Executed during simulator tick:
        1. Purge expired bundles across all active nodes.
        2. Opportunistically forward buffered bundles to direct neighbors.
        3. If neighbor is destination, deliver immediately.
        4. Clear delivered bundles from buffers.
        Returns list of delivery events.
        """
        deliveries = []
        tick = net.tick

        # Purge expired
        for nid, buf in self.buffers.items():
            node = net.nodes.get(nid)
            if not node or not node.alive:
                continue
            expired = buf.purge_expired(tick)
            self.total_expired += len(expired)

        # Process forwarding between neighbors
        for u_id, buf in list(self.buffers.items()):
            u_node = net.nodes.get(u_id)
            if not u_node or not u_node.alive:
                continue

            neighbors = [nb for nb in net.neighbors(u_id) if net.nodes[nb].alive]
            if not neighbors:
                continue

            for b_id, bundle in list(buf.bundles.items()):
                if b_id in self.delivered_bundles:
                    buf.remove(b_id)
                    continue

                # 1. Check direct delivery to destination
                if bundle.dst in neighbors:
                    # Direct delivery
                    self.delivered_bundles.add(bundle.bundle_id)
                    self.total_delivered += 1
                    buf.remove(b_id)
                    path = bundle.path + [bundle.dst]

                    pkt_obj = bundle.payload.get("pkt") if isinstance(bundle.payload, dict) else None
                    cat_name = "ACK" if (isinstance(bundle.payload, dict) and bundle.payload.get("is_ack")) else (
                        getattr(pkt_obj, "category", None) or f"P{bundle.priority}"
                    )
                    if hasattr(net, "tx_data"):
                        net.tx_data += 1
                    if hasattr(net, "current_transmissions"):
                        net.current_transmissions.append({
                            "from": u_id,
                            "to": bundle.dst,
                            "kind": "ACK" if cat_name == "ACK" else "DTN",
                            "priority": bundle.priority,
                            "category": cat_name,
                            "msg_id": bundle.bundle_id,
                        })
                    if hasattr(net, "energy_mgr"):
                        net.energy_mgr.consume_tx(u_id, net)
                        net.energy_mgr.consume_rx(bundle.dst, net)

                    deliveries.append({
                        "bundle_id": bundle.bundle_id,
                        "src": bundle.src,
                        "dst": bundle.dst,
                        "priority": bundle.priority,
                        "created_tick": bundle.created_tick,
                        "delay": tick - bundle.created_tick,
                        "path": path,
                        "hops": len(path) - 1,
                        "payload": bundle.payload,
                    })
                    continue

                # 2. Opportunistic forwarding (prefer mobile mule / drone relays first)
                if bundle.copies_made < bundle.max_copies:
                    ordered_neighbors = sorted(
                        neighbors,
                        key=lambda nid: 0 if getattr(net.nodes[nid], "role", "relay") == "mule" else 1,
                    )
                    for v_id in ordered_neighbors:
                        if v_id in bundle.visited:
                            continue
                        v_buf = self.buffers.setdefault(v_id, DTNNodeBuffer(v_id, self.default_capacity))
                        if not v_buf.is_full() or bundle.priority == 0:
                            fwd_copy = bundle.clone()
                            fwd_copy.hops += 1
                            fwd_copy.visited.add(v_id)
                            fwd_copy.path.append(v_id)
                            ok, evicted = v_buf.add(fwd_copy, tick)
                            if ok:
                                bundle.copies_made += 1
                                self.total_forwarded += 1
                                pkt_obj = bundle.payload.get("pkt") if isinstance(bundle.payload, dict) else None
                                cat_name = "ACK" if (isinstance(bundle.payload, dict) and bundle.payload.get("is_ack")) else (
                                    getattr(pkt_obj, "category", None) or f"P{bundle.priority}"
                                )
                                if hasattr(net, "tx_data"):
                                    net.tx_data += 1
                                if hasattr(net, "current_transmissions"):
                                    net.current_transmissions.append({
                                        "from": u_id,
                                        "to": v_id,
                                        "kind": "ACK" if cat_name == "ACK" else "DTN",
                                        "priority": bundle.priority,
                                        "category": cat_name,
                                        "msg_id": bundle.bundle_id,
                                    })
                                if hasattr(net, "energy_mgr"):
                                    net.energy_mgr.consume_tx(u_id, net)
                                    net.energy_mgr.consume_rx(v_id, net)
                                if evicted:
                                    self.total_overflow_drops += 1
                                if bundle.copies_made >= bundle.max_copies:
                                    break

        # Anti-entropy cleanup of delivered bundles
        if self.delivered_bundles:
            for buf in self.buffers.values():
                for del_id in list(buf.bundles.keys()):
                    if del_id in self.delivered_bundles:
                        buf.remove(del_id)

        return deliveries

    def buffer_size(self, node_id: int) -> int:
        buf = self.buffers.get(node_id)
        return len(buf.bundles) if buf else 0

    def get_node_bundles(self, node_id: int) -> List[dict]:
        buf = self.buffers.get(node_id)
        if not buf:
            return []
        return [
            {
                "bundle_id": b.bundle_id,
                "src": b.src,
                "dst": b.dst,
                "priority": b.priority,
                "hops": b.hops,
                "copies_made": b.copies_made,
                "created_tick": b.created_tick,
            }
            for b in buf.bundles.values()
        ]

    def total_buffered_bundles(self) -> int:
        return sum(len(b.bundles) for b in self.buffers.values())

    def summary(self) -> dict:
        return {
            "total_buffered": self.total_buffered,
            "current_buffered": self.total_buffered_bundles(),
            "total_forwarded": self.total_forwarded,
            "total_delivered": self.total_delivered,
            "total_expired": self.total_expired,
            "total_overflow_drops": self.total_overflow_drops,
        }

