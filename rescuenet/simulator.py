"""
RescueNet 2.0 - Intelligent, Energy-Aware and Fault-Tolerant Emergency Communication Network.

Upgrades:
  * Baseline Flooding & AODV-style routing preserved with 100% backward compatibility.
  * Reliable Message Delivery: Unique IDs, End-to-End ACKs, Retransmissions, Duplicate suppression, TTL.
  * Store-Carry-Forward (DTN): Disconnected partition buffering, opportunistic neighbor forwarding, reconnection delivery.
  * Energy-Aware Routing: Battery tracking (Tx/Rx/Fwd costs), low-battery route avoidance, node depletion, recharge.
  * Adaptive Routing: Topology, churn, mobility, partition sensing, dynamic protocol selection with human-readable rationale.
  * Smart SOS Alert System: 6 disaster categories (SOS, MEDICAL, TRAPPED PERSON, RESCUE REQUEST, FOOD AND WATER, GENERAL INFO),
    simulated GPS coordinates, prominent alert feed.
  * Network Congestion Management: Queue occupancy, waiting times, threshold detection, starvation prevention aging.
"""
import copy
from collections import defaultdict
import heapq
import itertools
import math
import random
from typing import Dict, List, Optional, Set, Tuple

# Modular Subsystems
from reliable_delivery import ReliableDeliveryManager, DeliveryStatus
from store_carry_forward import StoreCarryForwardEngine, DTNBundle
from energy_manager import EnergyManager
from adaptive_routing import AdaptiveRoutingController
from emergency_manager import EmergencyManager, EmergencyCategory, CATEGORY_PRIORITIES
from congestion_manager import CongestionManager, CongestionLevel
from dropped_store import DroppedMessageStore

# Emergency Priorities
SOS = 0
MEDICAL = 1
TRAPPED_PERSON = 2
RESCUE_REQUEST = 3
FOOD_AND_WATER = 4
INFO = 5
GENERAL_INFO = 5

PRIORITY_NAMES = {
    SOS: "SOS",
    MEDICAL: "MEDICAL",
    TRAPPED_PERSON: "TRAPPED PERSON",
    RESCUE_REQUEST: "RESCUE REQUEST",
    FOOD_AND_WATER: "FOOD AND WATER",
    INFO: "INFO",
}

PRIORITY_BY_NAME = {
    "SOS": SOS,
    "MEDICAL": MEDICAL,
    "TRAPPED": TRAPPED_PERSON,
    "TRAPPED PERSON": TRAPPED_PERSON,
    "RESCUE": RESCUE_REQUEST,
    "RESCUE REQUEST": RESCUE_REQUEST,
    "FOOD": FOOD_AND_WATER,
    "FOOD AND WATER": FOOD_AND_WATER,
    "INFO": INFO,
    "GENERAL INFORMATION": GENERAL_INFO,
    "GENERAL INFO": GENERAL_INFO,
}

DATA, RREQ, RREP, RERR, ACK = "DATA", "RREQ", "RREP", "RERR", "ACK"
CONTROL = (RREQ, RREP, RERR, ACK)

ROUTE_LIFETIME = 60      # ticks a route stays valid without use
DISCOVERY_TIMEOUT = 8    # ticks before an RREQ is retried
DISCOVERY_RETRIES = 3
PENDING_LIMIT = 20       # packets buffered per destination while discovering
DATA_TTL = 25
RREQ_TTL = 16


class Packet:
    _ids = itertools.count(1)

    def __init__(self, kind, src, dst, priority=INFO, created=0, msg_id=None, category="INFO"):
        self.id = next(Packet._ids)
        self.kind = kind
        self.src = src
        self.dst = dst
        self.priority = priority
        self.created = created
        self.ttl = DATA_TTL
        self.hops = 0
        self.prev = None
        self.next_hop = None
        self.rreq_id = None
        self.target = None       # RREP: found dst; RERR: unreachable dst
        self.path = []
        self.msg_id = msg_id
        self.category = category
        self.ack_msg_id = None   # For ACK packets: msg_id acknowledged
        self.cost = 0.0          # Route cost metric for energy-aware paths

    def clone(self):
        p = copy.copy(self)
        p.path = list(self.path)
        return p


class Route:
    def __init__(self, next_hop, hops, expiry, cost=0.0):
        self.next_hop = next_hop
        self.hops = hops
        self.expiry = expiry
        self.cost = cost
        self.precursors = set()
        self.last_energy_probe = -100


class Node:
    def __init__(self, nid, x, y, role="relay"):
        self.id = nid
        self.x = x
        self.y = y
        self.alive = True
        self.role = role  # 'hq', 'relay', 'mule'
        self.mule_dir = 1
        self.mule_trail = []
        self.reset_state()

    def reset_state(self):
        self.queue = []
        self.routes = {}
        self.seen_rreq = {}  # (src, rreq_id) -> best_cost seen
        self.seen_flood = set()
        self.pending = defaultdict(list)
        self.discovering = {}
        self.rreq_counter = 0


class Network:
    def __init__(
        self,
        n=25,
        area=100.0,
        radio=28.0,
        capacity=3,
        queue_limit=30,
        protocol="aodv",
        priority=True,
        mobility=0.0,
        traffic_rate=1.0,
        n_flows=6,
        seed=1,
        energy_aware=True,
        enable_scf_fallback=True,
        ack_timeout=12,
        max_retries=3,
        channel_loss=0.0,
    ):
        self.n = n
        self.area = area
        self.radio = radio
        self.capacity = capacity
        self.queue_limit = queue_limit
        self.protocol = protocol
        self.priority = priority
        self.mobility = mobility
        self.traffic_rate = traffic_rate
        self.n_flows = n_flows
        self.seed = seed
        self.energy_aware = energy_aware
        self.enable_scf_fallback = enable_scf_fallback
        self.ack_timeout = ack_timeout
        self.max_retries = max_retries
        self.channel_loss = max(0.0, min(0.5, float(channel_loss)))

        self.rng = random.Random(seed)
        self.tick = 0
        self._seq = itertools.count()
        self.inbox = defaultdict(list)
        self._nbr_cache = None
        self.partitioned = False
        self.nodes = {}
        # Operator-added links supplement the distance-based radio graph.
        # They are in-memory simulation links and reset with a new scenario.
        self.manual_links = set()

        # Initialize Modular Subsystems
        self.reliable_mgr = ReliableDeliveryManager(ack_timeout=ack_timeout, max_retries=max_retries)
        self.scf = StoreCarryForwardEngine(default_capacity=20, default_ttl=80, max_copies=4)
        self.energy_mgr = EnergyManager(energy_aware=energy_aware)
        self.adaptive_controller = AdaptiveRoutingController(mode="auto" if protocol == "auto" else protocol)
        self.emergency_mgr = EmergencyManager()
        self.congestion_mgr = CongestionManager()
        self.dropped_store = DroppedMessageStore()

        self._place_nodes()
        self.flows = self._make_flows()
        self.reset_metrics()

    # ------------------------------------------------------------ setup
    def _place_nodes(self):
        for _ in range(300):
            self.nodes = {
                i: Node(i, self.rng.uniform(0, self.area), self.rng.uniform(0, self.area))
                for i in range(self.n)
            }
            self._topology_changed()
            if self.is_connected():
                self._post_node_init()
                return
        # Fallback placement
        self._post_node_init()

    def _post_node_init(self):
        for nid, nd in self.nodes.items():
            self.energy_mgr.init_node(nid, 100.0)
            self.scf.init_node(nid, 20)
            if nid in (0, 1):
                nd.role = "hq"
        # Nodes 0 and 1 designated as rescue team nodes by default
        if self.n > 1:
            self.emergency_mgr.set_rescue_team([0, 1])

    def add_drone(self, x=None, y=None) -> int:
        """Deploys an autonomous patrolling DTN Rescue Drone (Data Mule) to bridge partitions."""
        nid = max(self.nodes.keys(), default=-1) + 1
        px = x if x is not None else self.area * 0.25
        py = y if y is not None else self.area * 0.50
        drone = Node(nid, px, py, role="mule")
        drone.mule_trail = [(round(px, 1), round(py, 1))]
        self.nodes[nid] = drone
        self.n = len(self.nodes)
        self.energy_mgr.init_node(nid, 100.0)
        self.scf.init_node(nid, 50)
        self._topology_changed()
        self.log(f"Rescue Drone #{nid} deployed (Autonomous DTN Data Mule)")
        return nid

    def remove_drones(self) -> int:
        """Removes all patrolling Rescue Drone nodes."""
        drones = [nid for nid, nd in self.nodes.items() if nd.role == "mule"]
        for nid in drones:
            self.nodes.pop(nid, None)
            self.scf.buffers.pop(nid, None)
            self.energy_mgr.batteries.pop(nid, None)
            self.energy_mgr.depleted_nodes.discard(nid)
        if drones:
            self.n = len(self.nodes)
            self._topology_changed()
            self.log(f"Recalled {len(drones)} Rescue Drone(s)")
        return len(drones)

    def move_node(self, nid: int, x: float, y: float) -> bool:
        """Repositions a node interactively and refreshes topology."""
        nd = self.nodes.get(nid)
        if nd is None:
            return False
        nd.x = max(0.0, min(self.area, float(x)))
        nd.y = max(0.0, min(self.area, float(y)))
        self._topology_changed()
        return True

    def _make_flows(self):
        ids = list(self.nodes)
        flows = []
        while len(flows) < self.n_flows and self.n > 1:
            a, b = self.rng.sample(ids, 2)
            flows.append((a, b))
        return flows

    def reset_metrics(self):
        self.sent = defaultdict(int)
        self.delivered = defaultdict(int)
        self.delay_sum = defaultdict(float)
        self.hop_sum = 0
        self.tx_data = 0
        self.tx_ctrl = 0
        self.ctrl_by_kind = defaultdict(int)
        self.drops = defaultdict(int)
        self.drops_by_priority = defaultdict(int)
        self.discoveries = 0
        self.route_breaks = 0
        self.delivered_ids = set()
        self.broken_at = {}
        self.recovery_times = []
        self.history = []
        self.events = []
        self.last_paths = []
        self.reliable_mgr.reset()
        self.scf.clear()
        self.energy_mgr.reset(list(self.nodes.keys()))
        self.current_transmissions = []
        self.dropped_store.clear()
        self.channel_drops = 0

    # ------------------------------------------------------------ topology
    def dist(self, a, b):
        return math.hypot(a.x - b.x, a.y - b.y)

    def link_quality(self, a_id: int, b_id: int) -> float:
        """Returns estimated link delivery probability in [0.0, 1.0] based on distance & channel loss."""
        if not self.link_up(a_id, b_id):
            return 0.0
        if self.channel_loss <= 0.0:
            return 1.0
        d = self.dist(self.nodes[a_id], self.nodes[b_id])
        ratio = min(1.0, d / max(1e-6, self.radio))
        return max(0.05, 1.0 - self.channel_loss * (0.25 + 0.75 * (ratio ** 2)))

    def neighbors(self, nid):
        if self._nbr_cache is None:
            self._nbr_cache = {}
        if nid not in self._nbr_cache:
            me = self.nodes.get(nid)
            res = []
            if me and me.alive:
                for o in self.nodes.values():
                    if o.id != nid and o.alive and self.dist(me, o) <= self.radio:
                        if self.partitioned:
                            # Sever links between West (x < area/2) and East (x >= area/2)
                            mid = self.area / 2.0
                            if (me.x < mid and o.x >= mid) or (me.x >= mid and o.x < mid):
                                continue
                        res.append(o.id)
                for a, b in self.manual_links:
                    other = b if a == nid else a if b == nid else None
                    if other is not None and other in self.nodes and self.nodes[other].alive and other not in res:
                        res.append(other)
            self._nbr_cache[nid] = res
        return self._nbr_cache[nid]

    def link_up(self, a, b):
        return b in self.neighbors(a)

    def links(self):
        out = []
        for a in self.nodes:
            for b in self.neighbors(a):
                if a < b:
                    out.append((a, b))
        return out

    def add_manual_link(self, a, b):
        if a not in self.nodes or b not in self.nodes or a == b:
            return False
        if not self.nodes[a].alive or not self.nodes[b].alive:
            return False
        self.manual_links.add(tuple(sorted((a, b))))
        self._topology_changed()
        return True

    def remove_manual_link(self, a, b):
        pair = tuple(sorted((a, b)))
        if pair not in self.manual_links:
            return False
        self.manual_links.discard(pair)
        self._topology_changed()
        return True

    def is_connected(self):
        alive = [i for i, nd in self.nodes.items() if nd.alive]
        if not alive:
            return False
        seen, stack = {alive[0]}, [alive[0]]
        while stack:
            cur = stack.pop()
            for nb in self.neighbors(cur):
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        return len(seen) == len(alive)

    def _topology_changed(self):
        self._nbr_cache = None

    def partition_groups(self):
        """Partitions the network into isolated West/East groups."""
        self.partitioned = True
        self._topology_changed()
        self.log("NETWORK PARTITIONED: West & East clusters disconnected.")

    def reconnect_groups(self):
        """Restores connectivity between partitioned groups."""
        self.partitioned = False
        self._topology_changed()
        self.log("NETWORK RECONNECTED: West & East clusters reconnected.")

    # ------------------------------------------------------------ failures & recovery
    def kill(self, nid):
        node = self.nodes.get(nid)
        if node is None or not node.alive:
            return
        preserved_count = 0
        for item in node.queue:
            pkt = item[2]
            if pkt.kind == DATA:
                # Store dropped message in the recovery vault instead of losing it!
                self.dropped_store.store_dropped(nid, pkt, "Node Inactive / Queue Drop", self.tick)
                preserved_count += 1
            self._drop(pkt, "node_failure")

        for dst, buf in list(node.pending.items()):
            for pkt in buf:
                if pkt.kind == DATA:
                    self.dropped_store.store_dropped(nid, pkt, "Node Inactive / Pending Buffer Drop", self.tick)
                    preserved_count += 1
                self._drop(pkt, "node_failure")

        node.alive = False
        node.reset_state()
        self._topology_changed()
        if preserved_count > 0:
            self.log(f"Node {nid} FAILED (Preserved {preserved_count} dropped messages in Recovery Vault)")
        else:
            self.log(f"Node {nid} FAILED")

    def revive(self, nid):
        node = self.nodes.get(nid)
        if node is None or node.alive:
            return
        node.alive = True
        node.reset_state()
        if self.energy_mgr.is_depleted(nid):
            self.energy_mgr.recharge(nid, 100.0)
        self._topology_changed()

        # RETRIEVE AND FORWARD STORED DROPPED MESSAGES UPON REVIVAL!
        restored = self.dropped_store.restore_and_forward(nid, self.tick)
        if restored:
            active_proto = self.adaptive_controller.active_protocol if self.protocol == "auto" else self.protocol
            for rec in restored:
                p = rec.pkt
                p.created = self.tick  # Refresh packet timestamp
                if active_proto == "flood":
                    node.seen_flood.add(p.id)
                    self.enqueue(node, p)
                elif active_proto == "scf":
                    self.scf.store_bundle(nid, rec.msg_id, p.src, p.dst, p.priority, self.tick, {"pkt": p})
                else:
                    self.route_data(node, p)
            self.log(f"Node {nid} RECOVERED: Forwarded {len(restored)} restored messages from Vault!")
        else:
            self.log(f"Node {nid} RECOVERED")

    def recharge_node(self, nid, amount=100.0):
        self.energy_mgr.recharge(nid, amount, self)

    def log(self, msg):
        self.events.append(f"t={self.tick}: {msg}")
        del self.events[:-60]

    # ------------------------------------------------------------ queues & congestion
    def _key(self, pkt, enqueued_tick=None):
        if pkt.kind in CONTROL:
            return -1.0
        prio = pkt.priority if self.priority else 0
        eq_tick = enqueued_tick if enqueued_tick is not None else self.tick
        return self.congestion_mgr.compute_scheduling_key(
            prio, eq_tick, self.tick, is_control=False
        )

    def _drop(self, pkt, reason):
        if pkt.kind == DATA:
            self.drops[reason] += 1
            self.drops_by_priority[pkt.priority] += 1
            self.congestion_mgr.record_drop(reason)

    def enqueue(self, node, pkt):
        enqueued_tick = self.tick
        key = self._key(pkt, enqueued_tick)
        if len(node.queue) >= self.queue_limit:
            worst = max(node.queue, key=lambda e: (e[0], e[1]))
            if self.priority and key < worst[0]:
                node.queue.remove(worst)
                heapq.heapify(node.queue)
                self._drop(worst[2], "queue_overflow")
            else:
                self._drop(pkt, "queue_overflow")
                return
        heapq.heappush(node.queue, (key, next(self._seq), pkt, enqueued_tick))

    # ------------------------------------------------------------ sending
    def originate(self, src, dst, priority=INFO, category=None, description=None):
        node = self.nodes.get(src)
        if node is None or not node.alive or src == dst:
            return None

        cat_str = category or PRIORITY_NAMES.get(priority, "INFO")
        prio_val = self.emergency_mgr.get_priority(cat_str) if category else priority

        # 1. Register with Reliable Delivery Subsystem
        lat, lng = self.emergency_mgr.node_to_simulated_coords(node.x, node.y)
        coords = {"lat": lat, "lng": lng}
        record = self.reliable_mgr.create_message(
            src=src,
            dst=dst,
            priority=prio_val,
            category=cat_str,
            description=description or f"{cat_str} from Node {src}",
            tick=self.tick,
            coordinates=coords,
        )

        # 2. Register emergency alert with cryptographic HMAC integrity tag
        alert = self.emergency_mgr.create_alert(
            alert_id=record.msg_id,
            category=cat_str,
            sender_id=src,
            target_id=dst,
            timestamp=self.tick,
            node_x=node.x,
            node_y=node.y,
            custom_desc=description,
        )
        record.auth_tag = alert.auth_tag
        record.verified = alert.verified

        pkt = Packet(DATA, src, dst, prio_val, self.tick, msg_id=record.msg_id, category=cat_str)
        self.sent[prio_val] += 1
        pkt.path = [src]

        # Determine effective protocol
        active_proto = self.adaptive_controller.update_tick(self) if self.protocol == "auto" else self.protocol

        if active_proto == "flood":
            node.seen_flood.add(pkt.id)
            self.reliable_mgr.mark_in_transit(record.msg_id, self.tick)
            self.enqueue(node, pkt)
        elif active_proto == "scf":
            # Store-Carry-Forward mode
            self.reliable_mgr.mark_in_transit(record.msg_id, self.tick)
            self.scf.store_bundle(src, record.msg_id, src, dst, prio_val, self.tick, {"pkt": pkt})
        else:
            # AODV-style routing
            self.reliable_mgr.mark_in_transit(record.msg_id, self.tick)
            self.route_data(node, pkt)

        return pkt

    def valid_route(self, node, dst):
        r = node.routes.get(dst)
        if r and r.expiry >= self.tick and self.nodes[r.next_hop].alive:
            # If energy-aware is enabled and the next hop is depleted, route is invalid
            if self.energy_aware and self.energy_mgr.is_depleted(r.next_hop):
                return None
            return r
        return None

    def route_data(self, node, pkt):
        stale = node.routes.get(pkt.dst)
        if stale and (not self.nodes[stale.next_hop].alive or (self.energy_aware and self.energy_mgr.is_depleted(stale.next_hop))):
            del node.routes[pkt.dst]
            self.route_breaks += 1
            self.broken_at.setdefault((pkt.src, pkt.dst), self.tick)
            self.log(f"Node {node.id}: next hop {stale.next_hop} down/depleted, rediscovering route to {pkt.dst}")

        r = self.valid_route(node, pkt.dst)
        if r:
            # Proactive energy-aware rerouting around critically low intermediate relays
            if (
                self.energy_aware
                and r.next_hop != pkt.dst
                and self.energy_mgr.is_critical(r.next_hop)
                and self.tick - r.last_energy_probe >= 25
                and pkt.dst not in node.discovering
                and len(self.neighbors(node.id)) > 1
            ):
                r.last_energy_probe = self.tick
                self.start_discovery(node, pkt.dst, 1)

            pkt.next_hop = r.next_hop
            r.expiry = self.tick + ROUTE_LIFETIME
            if pkt.prev is not None:
                r.precursors.add(pkt.prev)
            self.enqueue(node, pkt)
            return

        buf = node.pending[pkt.dst]
        if len(buf) >= PENDING_LIMIT:
            self._drop(buf.pop(0), "pending_overflow")
        buf.append(pkt)

        if pkt.dst not in node.discovering:
            self.start_discovery(node, pkt.dst, 1)

    def start_discovery(self, node, dst, tries):
        node.rreq_counter += 1
        node.discovering[dst] = {"t": self.tick, "tries": tries}
        rq = Packet(RREQ, node.id, dst, created=self.tick)
        rq.rreq_id = node.rreq_counter
        rq.ttl = RREQ_TTL
        rq.cost = 0.0
        node.seen_rreq[(rq.src, rq.rreq_id)] = 0.0
        self.discoveries += 1
        self.enqueue(node, rq)

    def _reschedule_queue(self, node):
        """Re-evaluates priority keys for queued DATA packets so starvation aging takes effect."""
        if not self.priority or not node.queue:
            return
        updated = []
        changed = False
        for item in node.queue:
            key, seq, pkt = item[0], item[1], item[2]
            eq_tick = item[3] if len(item) >= 4 else pkt.created
            if pkt.kind == DATA and pkt.priority > 0 and (self.tick - eq_tick) > self.congestion_mgr.starvation_ticks:
                new_key = self._key(pkt, eq_tick)
                if abs(new_key - key) > 1e-6:
                    changed = True
                    key = new_key
            updated.append((key, seq, pkt, eq_tick))
        if changed:
            heapq.heapify(updated)
            node.queue = updated

    def transmit(self, node):
        self._reschedule_queue(node)
        for _ in range(self.capacity):
            if not node.queue:
                break
            elem = heapq.heappop(node.queue)
            pkt = elem[2]
            self.send_phy(node, pkt)

    def send_phy(self, node, pkt):
        is_ctrl = pkt.kind in CONTROL
        active_proto = self.adaptive_controller.active_protocol if self.protocol == "auto" else self.protocol
        broadcast = pkt.kind == RREQ or (pkt.kind == DATA and active_proto == "flood")

        # Energy consumption for Transmission
        alive = self.energy_mgr.consume_tx(node.id, self, is_ctrl=is_ctrl)
        if not alive:
            return

        if is_ctrl:
            self.tx_ctrl += 1
            self.ctrl_by_kind[pkt.kind] += 1
        else:
            self.tx_data += 1

        cat_name = getattr(pkt, "category", None) or PRIORITY_NAMES.get(pkt.priority, "INFO")
        mid = getattr(pkt, "msg_id", None) or getattr(pkt, "ack_msg_id", None) or f"{pkt.kind}-{pkt.id}"

        if broadcast:
            for nb in self.neighbors(node.id):
                if self.channel_loss > 0.0 and self.rng.random() > self.link_quality(node.id, nb):
                    self.channel_drops += 1
                    continue
                self.current_transmissions.append({
                    "from": node.id,
                    "to": nb,
                    "kind": pkt.kind,
                    "priority": pkt.priority,
                    "category": cat_name,
                    "msg_id": mid,
                })
                self.energy_mgr.consume_rx(nb, self, is_ctrl=is_ctrl)
                c = pkt.clone()
                c.prev = node.id
                if c.kind == DATA:
                    c.path.append(nb)
                self.inbox[nb].append(c)
            return

        nh = pkt.next_hop
        if nh is not None and self.link_up(node.id, nh):
            if self.channel_loss > 0.0 and self.rng.random() > self.link_quality(node.id, nh):
                self.channel_drops += 1
                self._drop(pkt, "channel_loss")
                return
            self.current_transmissions.append({
                "from": node.id,
                "to": nh,
                "kind": pkt.kind,
                "priority": pkt.priority,
                "category": cat_name,
                "msg_id": mid,
            })
            self.energy_mgr.consume_rx(nh, self, is_ctrl=is_ctrl)
            c = pkt.clone()
            c.prev = node.id
            if c.kind == DATA:
                c.path.append(nh)
            self.inbox[nh].append(c)
        else:
            self.link_break(node, pkt)

    def link_break(self, node, pkt):
        self.route_breaks += 1
        r = node.routes.pop(pkt.dst if pkt.kind == DATA else pkt.target, None)
        if r:
            for pre in r.precursors:
                if self.nodes[pre].alive and self.link_up(node.id, pre):
                    err = Packet(RERR, node.id, pre, created=self.tick)
                    err.target = pkt.dst
                    err.next_hop = pre
                    self.enqueue(node, err)
        if pkt.kind == DATA:
            self.broken_at.setdefault((pkt.src, pkt.dst), self.tick)
            self.log(f"Link break at node {node.id} for flow {pkt.src}->{pkt.dst}; local repair")
            pkt.next_hop = None
            buf = node.pending[pkt.dst]
            if len(buf) >= PENDING_LIMIT:
                self._drop(buf.pop(0), "pending_overflow")
            buf.append(pkt)
            if pkt.dst not in node.discovering:
                self.start_discovery(node, pkt.dst, 1)

    # ------------------------------------------------------------ receiving
    def receive(self, node, pkt):
        if pkt.kind == RREQ:
            self.on_rreq(node, pkt)
        elif pkt.kind == RREP:
            self.on_rrep(node, pkt)
        elif pkt.kind == RERR:
            self.on_rerr(node, pkt)
        elif pkt.kind == ACK:
            self.on_ack(node, pkt)
        else:
            self.on_data(node, pkt)

    def install_route(self, node, dst, next_hop, hops, cost=0.0):
        cur = node.routes.get(dst)
        # Energy-aware route comparison: avoid critically low battery nodes
        if cur and cur.expiry >= self.tick and cur.next_hop in self.neighbors(node.id):
            if self.energy_aware:
                cur_crit = (cur.next_hop != dst) and self.energy_mgr.is_critical(cur.next_hop)
                new_crit = (next_hop != dst) and self.energy_mgr.is_critical(next_hop)
                if cur_crit and not new_crit:
                    pass  # Allow healthy new route to replace critically-low route
                elif cur.cost <= cost and not cur_crit:
                    cur.expiry = self.tick + ROUTE_LIFETIME
                    return
            elif cur.hops <= hops:
                cur.expiry = self.tick + ROUTE_LIFETIME
                return

        r = Route(next_hop, hops, self.tick + ROUTE_LIFETIME, cost=cost)
        if cur:
            r.precursors = cur.precursors
        node.routes[dst] = r

    def _node_routing_cost(self, node_id: int) -> float:
        """Computes per-hop routing cost combining hop, residual battery, and congestion."""
        hop_cost = 1.0
        if self.energy_aware:
            batt = self.energy_mgr.get_battery(node_id)
            hop_cost += 20.0 / max(batt, 1.0)
            if self.energy_mgr.is_critical(node_id):
                hop_cost += 50.0
            if node_id in self.congestion_mgr.congested_nodes:
                hop_cost += 12.0
        return hop_cost

    def on_rreq(self, node, pkt):
        key = (pkt.src, pkt.rreq_id)
        hop_cost = self._node_routing_cost(node.id)
        total_cost = pkt.cost + hop_cost

        prev_best = node.seen_rreq.get(key)
        if prev_best is not None:
            if not self.energy_aware or total_cost >= prev_best - 10.0:
                return
        node.seen_rreq[key] = total_cost

        self.install_route(node, pkt.src, pkt.prev, pkt.hops + 1, cost=total_cost)

        known = self.valid_route(node, pkt.dst)
        if node.id == pkt.dst or known:
            rep = Packet(RREP, node.id, pkt.src, created=self.tick)
            rep.target = pkt.dst
            rep.hops = 0 if node.id == pkt.dst else known.hops
            rep.cost = 0.0 if node.id == pkt.dst else known.cost
            rep.next_hop = pkt.prev
            self.enqueue(node, rep)
        elif pkt.ttl > 1:
            fwd = pkt.clone()
            fwd.ttl -= 1
            fwd.hops += 1
            fwd.cost = total_cost
            self.enqueue(node, fwd)

    def on_rrep(self, node, pkt):
        hop_cost = self._node_routing_cost(node.id)
        fwd_cost = pkt.cost + hop_cost
        self.install_route(node, pkt.target, pkt.prev, pkt.hops + 1, cost=fwd_cost)
        if node.id == pkt.dst:
            node.discovering.pop(pkt.target, None)
            buf = node.pending.pop(pkt.target, [])
            for p in buf:
                self.route_data(node, p)
            return
        back = self.valid_route(node, pkt.dst)
        if back:
            fwd = pkt.clone()
            fwd.hops += 1
            fwd.cost = fwd_cost
            fwd.next_hop = back.next_hop
            self.enqueue(node, fwd)

    def on_rerr(self, node, pkt):
        r = node.routes.get(pkt.target)
        if r and r.next_hop == pkt.prev:
            del node.routes[pkt.target]
            for pre in r.precursors:
                if self.nodes[pre].alive and self.link_up(node.id, pre):
                    err = Packet(RERR, node.id, pre, created=self.tick)
                    err.target = pkt.target
                    err.next_hop = pre
                    self.enqueue(node, err)

    def on_ack(self, node, pkt):
        """Processes end-to-end ACK packet returning to source."""
        if node.id == pkt.dst:
            # Reached original message sender!
            self.reliable_mgr.on_ack_received(pkt.ack_msg_id, self.tick, route=pkt.path)
            self.emergency_mgr.update_status(pkt.ack_msg_id, "Delivered", delivered_tick=self.tick, route=pkt.path)
            self.log(f"ACK for {pkt.ack_msg_id} successfully delivered to Node {node.id}")
            return

        # Forward ACK toward source
        active_proto = self.adaptive_controller.active_protocol if self.protocol == "auto" else self.protocol
        if active_proto == "flood":
            if pkt.id in node.seen_flood:
                return
            node.seen_flood.add(pkt.id)
            self.enqueue(node, pkt)
        else:
            back = self.valid_route(node, pkt.dst)
            if back:
                fwd = pkt.clone()
                fwd.next_hop = back.next_hop
                self.enqueue(node, fwd)
            else:
                self.route_data(node, pkt)

    def send_ack(self, pkt):
        """Constructs and dispatches end-to-end ACK back to message source."""
        dst_node = self.nodes.get(pkt.dst)
        if not dst_node or not dst_node.alive:
            return
        ack = Packet(ACK, src=pkt.dst, dst=pkt.src, priority=pkt.priority, created=self.tick)
        ack.ack_msg_id = pkt.msg_id
        ack.path = [pkt.dst]

        active_proto = self.adaptive_controller.active_protocol if self.protocol == "auto" else self.protocol
        if active_proto == "flood":
            dst_node.seen_flood.add(ack.id)
            self.enqueue(dst_node, ack)
        elif active_proto == "scf":
            self.scf.store_bundle(
                node_id=pkt.dst,
                bundle_id=f"ACK-{pkt.msg_id}",
                src=pkt.dst,
                dst=pkt.src,
                priority=0,  # ACKs have highest urgency
                tick=self.tick,
                payload={"is_ack": True, "ack_msg_id": pkt.msg_id, "data_path": pkt.path},
            )
        else:
            self.route_data(dst_node, ack)

    def on_data(self, node, pkt):
        active_proto = self.adaptive_controller.active_protocol if self.protocol == "auto" else self.protocol
        if active_proto == "flood":
            if pkt.id in node.seen_flood:
                return
            node.seen_flood.add(pkt.id)

        if node.id == pkt.dst:
            self.deliver(pkt)
            return

        pkt.ttl -= 1
        pkt.hops += 1
        if pkt.ttl <= 0:
            self._drop(pkt, "ttl_expired")
            return

        # Forwarding energy consumption
        self.energy_mgr.consume_fwd(node.id, self)

        if active_proto == "flood":
            self.enqueue(node, pkt)
        else:
            self.route_data(node, pkt)

    def deliver(self, pkt):
        # Prevent duplicate processing at destination
        if pkt.msg_id:
            if self.reliable_mgr.is_duplicate_at_dst(pkt.dst, pkt.msg_id):
                # Duplicate detected: re-send ACK to quell sender retransmissions, then drop duplicate
                self.send_ack(pkt)
                return
            self.reliable_mgr.record_dst_receipt(pkt.dst, pkt.msg_id, tick=self.tick, route=pkt.path)
            self.emergency_mgr.update_status(pkt.msg_id, "Delivered (Awaiting ACK)", delivered_tick=self.tick, route=pkt.path)

        if pkt.id in self.delivered_ids:
            return

        self.delivered_ids.add(pkt.id)
        self.delivered[pkt.priority] += 1
        self.delay_sum[pkt.priority] += self.tick - pkt.created
        self.hop_sum += len(pkt.path) - 1
        flow = (pkt.src, pkt.dst)
        if flow in self.broken_at:
            self.recovery_times.append(self.tick - self.broken_at.pop(flow))
        self.last_paths.append({"path": pkt.path, "priority": pkt.priority, "tick": self.tick})
        del self.last_paths[:-12]

        if pkt.priority == SOS:
            self.log(f"SOS {pkt.src}->{pkt.dst} delivered in {self.tick - pkt.created} ticks")

        # Send ACK packet back to source
        if pkt.msg_id:
            self.send_ack(pkt)

    # ------------------------------------------------------------ per-tick
    def move(self):
        changed = False
        for nd in self.nodes.values():
            if not nd.alive:
                continue
            if nd.role == "mule":
                # Autonomous Rescue Drone patrols across the zone (bridging West <-> East partitions!)
                speed = max(5.5, self.mobility * 3.0)
                nd.x += nd.mule_dir * speed
                if nd.x >= self.area - 10.0:
                    nd.x = self.area - 10.0
                    nd.mule_dir = -1
                elif nd.x <= 10.0:
                    nd.x = 10.0
                    nd.mule_dir = 1
                nd.y = max(12.0, min(self.area - 12.0, self.area * 0.5 + 26.0 * math.sin(self.tick * 0.22)))
                nd.mule_trail.append((round(nd.x, 1), round(nd.y, 1)))
                del nd.mule_trail[:-16]
                if self.energy_mgr.get_battery(nd.id) < 90.0:
                    self.energy_mgr.set_battery(nd.id, 98.0)
                changed = True
            elif self.mobility > 0:
                nd.x = min(self.area, max(0, nd.x + self.rng.uniform(-1, 1) * self.mobility))
                nd.y = min(self.area, max(0, nd.y + self.rng.uniform(-1, 1) * self.mobility))
                changed = True
        if changed:
            self._topology_changed()

    def generate_traffic(self):
        count = int(self.traffic_rate) + (1 if self.rng.random() < self.traffic_rate % 1 else 0)
        for _ in range(count):
            if not self.flows:
                return
            src, dst = self.rng.choice(self.flows)
            if not (self.nodes[src].alive and self.nodes[dst].alive):
                continue
            r = self.rng.random()
            pr = SOS if r < 0.10 else MEDICAL if r < 0.30 else INFO
            self.originate(src, dst, pr)

    def check_discovery(self):
        for node in self.nodes.values():
            if not node.alive:
                continue
            for dst, info in list(node.discovering.items()):
                if self.tick - info["t"] > DISCOVERY_TIMEOUT:
                    if info["tries"] < DISCOVERY_RETRIES:
                        self.start_discovery(node, dst, info["tries"] + 1)
                    else:
                        node.discovering.pop(dst)
                        for p in node.pending.pop(dst, []):
                            if self.enable_scf_fallback:
                                # Network partition / unreachable: store in DTN Store-Carry-Forward buffer!
                                self.scf.store_bundle(
                                    node.id, p.msg_id or str(p.id), p.src, p.dst, p.priority, self.tick, {"pkt": p}
                                )
                                self.log(f"Node {node.id}: no route to {dst}; buffered in DTN queue")
                            else:
                                self._drop(p, "no_route")

    def process_retransmissions(self):
        """Retransmits unacknowledged reliable messages that exceeded timeout."""
        to_retry = self.reliable_mgr.check_retransmissions_and_timeouts(self.tick)
        for rec in to_retry:
            src_node = self.nodes.get(rec.src)
            if src_node and src_node.alive:
                self.log(
                    f"Retransmitting {rec.msg_id} ({rec.src}->{rec.dst}, attempt {rec.retries}/{rec.max_retries})"
                )
                pkt = Packet(DATA, rec.src, rec.dst, rec.priority, self.tick, msg_id=rec.msg_id, category=rec.category)
                active_proto = self.adaptive_controller.active_protocol if self.protocol == "auto" else self.protocol
                if active_proto == "flood":
                    src_node.seen_flood.add(pkt.id)
                    self.enqueue(src_node, pkt)
                elif active_proto == "scf":
                    self.scf.store_bundle(rec.src, rec.msg_id, rec.src, rec.dst, rec.priority, self.tick, {"pkt": pkt})
                else:
                    self.route_data(src_node, pkt)

    def step(self, count=1):
        for _ in range(count):
            self.tick += 1

            # 1. Node mobility
            self.move()

            # 2. Adaptive routing controller evaluation
            if self.protocol == "auto":
                self.adaptive_controller.update_tick(self)

            # 3. Store-Carry-Forward opportunistic encounters & partition bridging
            scf_deliveries = self.scf.on_encounter_step(self)
            for d in scf_deliveries:
                payload = d.get("payload", {})
                if payload.get("is_ack"):
                    # Process ACK delivered via SCF
                    self.reliable_mgr.on_ack_received(payload["ack_msg_id"], self.tick, route=d["path"])
                    self.emergency_mgr.update_status(payload["ack_msg_id"], "Delivered", delivered_tick=self.tick, route=d["path"])
                    self.log(f"ACK {payload['ack_msg_id']} delivered via Store-Carry-Forward to Node {d['dst']}")
                else:
                    pkt = payload.get("pkt")
                    if not pkt:
                        pkt = Packet(DATA, d["src"], d["dst"], d["priority"], d["created_tick"], msg_id=d["bundle_id"])
                    pkt.path = d["path"]
                    self.deliver(pkt)
                    self.log(f"SCF bundle {d['bundle_id']} delivered to Node {d['dst']} after partition bridging!")

            # 4. Generate traffic
            self.generate_traffic()

            # 5. Process reliable delivery timeouts & retransmissions
            self.process_retransmissions()

            # 6. Physical packet exchange
            inbox, self.inbox = self.inbox, defaultdict(list)
            for nid, pkts in inbox.items():
                node = self.nodes.get(nid)
                if not node or not node.alive:
                    for p in pkts:
                        self._drop(p, "node_failure")
                    continue
                for p in pkts:
                    self.receive(node, p)

            # 7. Transmission per node
            self.current_transmissions = []
            for node in self.nodes.values():
                if node.alive:
                    self.transmit(node)

            # 8. Route discovery timeouts
            self.check_discovery()

            # 9. Congestion assessment
            self.congestion_mgr.update_tick(self)

            # 10. Metrics history sampling
            if self.tick % 10 == 0:
                tot = sum(self.sent.values())
                dl = sum(self.delivered.values())
                sos_sent = self.sent[SOS]
                sos_dl = self.delivered[SOS]
                self.history.append({
                    "tick": self.tick,
                    "sent": tot,
                    "delivered": dl,
                    "pdr": round(100 * dl / tot, 1) if tot else 0.0,
                    "pdr_sos": round(100 * sos_dl / sos_sent, 1) if sos_sent else 100.0,
                    "avg_battery": self.energy_mgr.summary(self.n)["avg_battery"],
                    "congestion": self.congestion_mgr.current_level,
                    "congested_count": len(self.congestion_mgr.congested_nodes),
                })

    # ------------------------------------------------------------ reporting
    def summary(self):
        tot = sum(self.sent.values())
        dl = sum(self.delivered.values())
        en_sum = self.energy_mgr.summary(self.n)
        cg_sum = self.congestion_mgr.summary(self)
        scf_sum = self.scf.summary()
        rel_sum = self.reliable_mgr.summary()

        out = {
            "protocol": self.protocol,
            "active_protocol": self.adaptive_controller.active_protocol if self.protocol == "auto" else self.protocol,
            "adaptive_reason": self.adaptive_controller.selection_reason,
            "priority": self.priority,
            "ticks": self.tick,
            "sent": tot,
            "delivered": dl,
            "pdr": round(100 * dl / tot, 1) if tot else 0.0,
            "avg_delay": round(sum(self.delay_sum.values()) / dl, 2) if dl else 0.0,
            "avg_hops": round(self.hop_sum / dl, 2) if dl else 0.0,
            "tx_data": self.tx_data,
            "tx_ctrl": self.tx_ctrl,
            "overhead": round((self.tx_data + self.tx_ctrl) / dl, 2) if dl else 0.0,
            "discoveries": self.discoveries,
            "route_breaks": self.route_breaks,
            "avg_recovery": round(sum(self.recovery_times) / len(self.recovery_times), 2)
            if self.recovery_times else 0.0,
            "recoveries": len(self.recovery_times),
            "drops": dict(self.drops),
            # RescueNet 2.0 metrics
            "avg_battery": en_sum["avg_battery"],
            "min_battery": en_sum["min_battery"],
            "depleted_nodes": en_sum["depleted_nodes"],
            "low_battery_nodes": en_sum["low_battery_nodes"],
            "network_lifetime": en_sum["first_depletion_tick"] if en_sum["first_depletion_tick"] is not None else self.tick,
            "total_energy_consumed": en_sum["total_energy_consumed"],
            "scf_buffered": scf_sum["current_buffered"],
            "scf_forwarded": scf_sum["total_forwarded"],
            "scf_delivered": scf_sum["total_delivered"],
            "scf_expired": scf_sum["total_expired"],
            "congestion_level": cg_sum["congestion_level"],
            "congested_count": cg_sum["congested_count"],
            "max_queue": cg_sum["max_queue_length"],
            "avg_wait_ticks": cg_sum["avg_wait_ticks"],
            "pdr_reliable": rel_sum["pdr_reliable"],
            "retransmissions": rel_sum["retransmissions"],
            "duplicates_suppressed": rel_sum["duplicates_suppressed"],
        }
        for p, name in PRIORITY_NAMES.items():
            s = self.sent[p]
            d = self.delivered[p]
            out[f"pdr_{name}"] = round(100 * d / s, 1) if s else 0.0
            out[f"delay_{name}"] = round(self.delay_sum[p] / d, 2) if d else 0.0
        return out

    def get_node_details(self, nid: int) -> Optional[dict]:
        """Returns deep inspection telemetry for a single node (routing table, queues, DTN, neighbors)."""
        nd = self.nodes.get(nid)
        if not nd:
            return None
        lat, lng = self.emergency_mgr.node_to_simulated_coords(nd.x, nd.y)
        routes = [
            {
                "dst": dst,
                "next_hop": r.next_hop,
                "hops": r.hops,
                "cost": round(r.cost, 2),
                "ttl_left": max(0, r.expiry - self.tick),
            }
            for dst, r in sorted(nd.routes.items())
            if r.expiry >= self.tick
        ]
        queue_items = [
            {
                "kind": item[2].kind,
                "msg_id": getattr(item[2], "msg_id", None) or getattr(item[2], "ack_msg_id", None) or f"#{item[2].id}",
                "src": item[2].src,
                "dst": item[2].dst,
                "category": getattr(item[2], "category", "CTRL"),
                "wait": max(0, self.tick - (item[3] if len(item) >= 4 else item[2].created)),
            }
            for item in sorted(nd.queue)[:15]
        ]
        return {
            "id": nd.id,
            "role": nd.role,
            "alive": nd.alive,
            "x": round(nd.x, 1),
            "y": round(nd.y, 1),
            "battery": round(self.energy_mgr.get_battery(nid), 1),
            "congested": nid in self.congestion_mgr.congested_nodes,
            "neighbors": self.neighbors(nid),
            "routes": routes,
            "queue_len": len(nd.queue),
            "queue_items": queue_items,
            "dtn_bundles": self.scf.get_node_bundles(nid),
            "vault_count": self.dropped_store.count_for_node(nid),
            "simulated_location": {"lat": round(lat, 5), "lng": round(lng, 5)},
        }

    def state(self):
        active_proto = self.adaptive_controller.active_protocol if self.protocol == "auto" else self.protocol
        graph_stats = self.adaptive_controller.analyze_network(self)
        ap_set = set(graph_stats.get("articulation_points", []))
        drones_count = sum(1 for nd in self.nodes.values() if nd.role == "mule" and nd.alive)

        node_states = []
        for n in self.nodes.values():
            lat, lng = self.emergency_mgr.node_to_simulated_coords(n.x, n.y)
            node_states.append({
                "id": n.id,
                "x": round(n.x, 1),
                "y": round(n.y, 1),
                "alive": n.alive,
                "role": n.role,
                "queue": len(n.queue),
                "battery": round(self.energy_mgr.get_battery(n.id), 1),
                "is_rescue": self.emergency_mgr.is_rescue_team(n.id),
                "congested": n.id in self.congestion_mgr.congested_nodes,
                "articulation": n.id in ap_set,
                "dtn_queue": self.scf.buffer_size(n.id),
                "vault_count": self.dropped_store.count_for_node(n.id),
                "trail": list(n.mule_trail) if n.role == "mule" else [],
                "simulated_location": {"lat": round(lat, 5), "lng": round(lng, 5), "label": "Simulated GPS"},
            })

        return {
            "tick": self.tick,
            "area": self.area,
            "radio": self.radio,
            "partitioned": self.partitioned,
            "config": {
                "protocol": self.protocol,
                "active_protocol": active_proto,
                "priority": self.priority,
                "n": self.n,
                "traffic_rate": self.traffic_rate,
                "capacity": self.capacity,
                "queue_limit": self.queue_limit,
                "mobility": self.mobility,
                "energy_aware": self.energy_aware,
                "channel_loss": self.channel_loss,
                "seed": self.seed,
            },
            "nodes": node_states,
            "links": self.links(),
            "paths": self.last_paths,
            "events": self.events[-16:],
            "summary": self.summary(),
            "history": self.history[-60:],
            "energy": self.energy_mgr.summary(self.n),
            "congestion": self.congestion_mgr.summary(self),
            "adaptive": {
                "mode": self.adaptive_controller.mode,
                "active": active_proto,
                "reason": self.adaptive_controller.selection_reason,
            },
            "graph_analytics": {
                "components": graph_stats.get("components", 1),
                "avg_degree": graph_stats.get("avg_degree", 0.0),
                "articulation_points": graph_stats.get("articulation_points", []),
                "drones": drones_count,
                "channel_drops": self.channel_drops,
            },
            "scf": self.scf.summary(),
            "reliable": self.reliable_mgr.summary(),
            "recent_alerts": self.emergency_mgr.get_alerts(limit=25),
            "active_sos": self.emergency_mgr.get_active_sos(),
            "transmissions": getattr(self, "current_transmissions", [])[-35:],
            "dropped_vault": self.dropped_store.summary(),
            "vault_messages": self.dropped_store.get_records(limit=25),
        }
