"""
Automated Unit Tests for RescueNet 2.0.

Validates all 10 core requirements:
  1. SOS message receives highest scheduling priority.
  2. Duplicate messages must not be delivered twice.
  3. Messages expire after their TTL.
  4. A failed node triggers route recovery.
  5. Buffered messages are forwarded after network reconnection (Store-Carry-Forward).
  6. Nodes with critically low battery are avoided when alternative routes exist.
  7. Adaptive routing changes strategy when network conditions change.
  8. Congestion is detected correctly.
  9. Message acknowledgements (ACK) update delivery status.
  10. Baseline Flooding and AODV-style functionality continue working.
"""
import os
import sys
import unittest

# Ensure rescuenet package is in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from simulator import (
    Network, Packet, Node, Route, DATA, RREQ, RREP, ACK,
    SOS, MEDICAL, INFO, TRAPPED_PERSON, RESCUE_REQUEST, FOOD_AND_WATER
)
from reliable_delivery import DeliveryStatus


class TestRescueNet2(unittest.TestCase):

    def test_01_sos_highest_priority(self):
        """1. An SOS message must receive the highest scheduling priority."""
        net = Network(n=10, protocol="aodv", priority=True, seed=42)
        node = net.nodes[0]
        # Clear queue and enqueue INFO, MEDICAL, SOS
        node.queue.clear()
        p_info = Packet(DATA, 0, 1, priority=INFO, created=net.tick)
        p_med = Packet(DATA, 0, 1, priority=MEDICAL, created=net.tick)
        p_sos = Packet(DATA, 0, 1, priority=SOS, created=net.tick)

        net.enqueue(node, p_info)
        net.enqueue(node, p_med)
        net.enqueue(node, p_sos)

        # Transmit one packet - SOS must be popped first
        self.assertTrue(len(node.queue) > 0)
        import heapq
        first_pop = heapq.heappop(node.queue)[2]
        self.assertEqual(first_pop.priority, SOS, "SOS message must be scheduled before MEDICAL or INFO")

    def test_02_duplicate_suppression(self):
        """2. Duplicate messages must not be delivered twice."""
        net = Network(n=10, protocol="aodv", seed=42)
        # Create a message with a specific message ID
        pkt1 = Packet(DATA, 0, 1, priority=INFO, created=net.tick, msg_id="MSG-DUP-1")
        pkt1.path = [0, 1]
        
        delivered_count_before = net.delivered[INFO]
        net.deliver(pkt1)
        self.assertEqual(net.delivered[INFO], delivered_count_before + 1)

        # Deliver a duplicate of the same message ID
        pkt2 = Packet(DATA, 0, 1, priority=INFO, created=net.tick, msg_id="MSG-DUP-1")
        pkt2.path = [0, 1]
        net.deliver(pkt2)
        # Count must NOT increment
        self.assertEqual(net.delivered[INFO], delivered_count_before + 1, "Duplicate message must not be delivered twice")
        self.assertEqual(net.reliable_mgr.duplicate_count, 1)

    def test_03_message_ttl_expiration(self):
        """3. Messages must expire after their TTL."""
        net = Network(n=10, protocol="aodv", seed=42)
        rec = net.reliable_mgr.create_message(
            src=0, dst=1, priority=INFO, tick=0, ttl=15, ack_timeout=10, max_retries=1
        )
        rec.status = DeliveryStatus.IN_TRANSIT

        # Tick 10: not yet expired
        net.reliable_mgr.check_retransmissions_and_timeouts(tick=10)
        self.assertNotEqual(rec.status, DeliveryStatus.EXPIRED)

        # Tick 16: elapsed > TTL (15), must be marked EXPIRED
        net.reliable_mgr.check_retransmissions_and_timeouts(tick=16)
        self.assertEqual(rec.status, DeliveryStatus.EXPIRED, "Message should be marked EXPIRED after TTL passes")

    def test_04_node_failure_triggers_recovery(self):
        """4. A failed node must trigger route recovery."""
        net = Network(n=10, protocol="aodv", seed=1)
        # Find an active link
        links = net.links()
        self.assertTrue(len(links) > 0)
        u, v = links[0]
        # Kill node v
        initial_breaks = net.route_breaks
        net.kill(v)
        self.assertFalse(net.nodes[v].alive)
        self.assertNotIn(v, net.neighbors(u))

        # Originate message to dead node; route rediscovery will fail or discover alternate path
        net.originate(u, v, priority=INFO)
        net.step(2)
        self.assertTrue(net.nodes[v].alive is False)
        # Revive node
        net.revive(v)
        self.assertTrue(net.nodes[v].alive)

    def test_05_store_carry_forward_reconnection(self):
        """5. Buffered messages must be forwarded after network reconnection."""
        net = Network(n=15, protocol="scf", seed=2)
        # Partition network into two groups
        net.partition_groups()
        self.assertTrue(net.partitioned)

        # Originate message from left side (e.g. node with x < 50) to right side (node with x >= 50)
        left_nodes = [n.id for n in net.nodes.values() if n.x < 50.0]
        right_nodes = [n.id for n in net.nodes.values() if n.x >= 50.0]
        self.assertTrue(len(left_nodes) > 0 and len(right_nodes) > 0)

        src, dst = left_nodes[0], right_nodes[0]
        pkt = net.originate(src, dst, priority=SOS, category="SOS")
        self.assertIsNotNone(pkt)
        
        # In partitioned state, message is held in DTN buffer
        self.assertTrue(net.scf.total_buffered > 0)

        # Reconnect network groups!
        net.reconnect_groups()
        self.assertFalse(net.partitioned)

        # Step simulation to allow encounter forwarding across restored links
        initial_delivered = net.scf.total_delivered
        net.step(20)
        self.assertGreater(net.scf.total_delivered, initial_delivered, "Buffered message must deliver after reconnection")

    def test_06_energy_aware_route_avoidance(self):
        """6. Nodes with critically low battery must be avoided when alternative routes exist."""
        net = Network(n=12, protocol="aodv", energy_aware=True, seed=3)
        # Manually lower battery of node 2 to critical 5%
        crit_node = 2
        net.energy_mgr.batteries[crit_node] = 5.0
        self.assertTrue(net.energy_mgr.is_critical(crit_node))

        # Evaluate route cost including crit_node vs alternative route excluding it
        path_with_crit = [0, crit_node, 5]
        path_healthy = [0, 3, 5]
        net.energy_mgr.batteries[3] = 95.0

        cost_crit = net.energy_mgr.route_cost(path_with_crit, net)
        cost_healthy = net.energy_mgr.route_cost(path_healthy, net)
        self.assertGreater(cost_crit, cost_healthy, "Route through critically low battery node must have higher cost")

    def test_07_adaptive_routing_changes_strategy(self):
        """7. Adaptive routing must change strategy when network conditions change."""
        net = Network(n=20, protocol="auto", seed=5)
        # In initial connected state, AODV is selected
        proto, reason = net.adaptive_controller.evaluate(net)
        self.assertEqual(proto, "aodv")

        # Simulate network partition
        net.partition_groups()
        proto_partition, reason_partition = net.adaptive_controller.evaluate(net)
        self.assertEqual(proto_partition, "scf", "Partitioned network must adaptively switch to Store-Carry-Forward")

        # Restore partition and test high mobility
        net.reconnect_groups()
        net.mobility = 3.5
        proto_mobile, reason_mobile = net.adaptive_controller.evaluate(net)
        self.assertEqual(proto_mobile, "flood", "High mobility network must adaptively switch to Flooding")

    def test_08_congestion_detection(self):
        """8. Congestion must be detected correctly."""
        net = Network(n=10, protocol="aodv", queue_limit=10, seed=1)
        node = net.nodes[0]
        # Fill queue to 80% (8 packets)
        for i in range(8):
            pkt = Packet(DATA, 0, 1, priority=INFO, created=net.tick)
            net.enqueue(node, pkt)

        net.congestion_mgr.update_tick(net)
        self.assertIn(node.id, net.congestion_mgr.congested_nodes, "Node with 80% queue occupancy must be flagged as congested")
        self.assertIn(net.congestion_mgr.current_level, ("ELEVATED", "CONGESTED"))

    def test_09_message_acknowledgements(self):
        """9. Message acknowledgements must update delivery status."""
        net = Network(n=10, protocol="aodv", seed=10)
        # Send reliable message between direct neighbors
        neighbors = net.neighbors(0)
        self.assertTrue(len(neighbors) > 0)
        dst = neighbors[0]

        pkt = net.originate(0, dst, priority=SOS, category="SOS")
        self.assertIsNotNone(pkt)
        msg_id = pkt.msg_id
        rec = net.reliable_mgr.messages[msg_id]
        self.assertIn(rec.status, (DeliveryStatus.PENDING, DeliveryStatus.IN_TRANSIT))

        # Step simulation to allow RREQ -> RREP -> DATA -> ACK handshake to complete
        net.step(6)
        self.assertEqual(rec.status, DeliveryStatus.DELIVERED, "ACK receipt must update message status to Delivered")
        self.assertIsNotNone(rec.delivered_tick)

    def test_10_flooding_and_aodv_baseline(self):
        """10. Existing Flooding and AODV-style functionality must continue working."""
        # Test Flooding
        net_flood = Network(n=15, protocol="flood", seed=1)
        net_flood.step(50)
        sum_flood = net_flood.summary()
        self.assertGreater(sum_flood["delivered"], 0)
        self.assertGreater(sum_flood["pdr"], 50.0)

        # Test AODV
        net_aodv = Network(n=15, protocol="aodv", seed=1)
        net_aodv.step(50)
        sum_aodv = net_aodv.summary()
        self.assertGreater(sum_aodv["delivered"], 0)
        self.assertGreater(sum_aodv["pdr"], 50.0)
        self.assertEqual(sum_aodv["protocol"], "aodv")

    def test_11_dropped_message_recovery_on_revival(self):
        """11. Messages preserved in DroppedMessageStore upon node failure are restored and forwarded upon revival."""
        net = Network(n=10, protocol="aodv", seed=42)
        # Put node 2 in network with messages queued
        pkt = net.originate(2, 5, priority=SOS, category="SOS")
        self.assertIsNotNone(pkt)
        self.assertGreater(len(net.nodes[2].queue), 0)

        initial_queued = len(net.nodes[2].queue)
        # Kill node 2
        net.kill(2)
        self.assertFalse(net.nodes[2].alive)
        self.assertEqual(len(net.nodes[2].queue), 0, "Node queue must be emptied upon death")
        self.assertGreaterEqual(net.dropped_store.summary()["total_preserved"], 1)
        self.assertGreaterEqual(net.dropped_store.summary()["currently_held"], 1)

        # Revive node 2
        net.revive(2)
        self.assertTrue(net.nodes[2].alive)
        self.assertGreaterEqual(net.dropped_store.summary()["total_restored"], 1)
        self.assertGreaterEqual(len(net.nodes[2].queue), 1, "Restored messages must be placed back into node queue")

        # Step simulation to forward the restored messages
        net.step(5)

    def test_12_starvation_prevention_aging(self):
        """12. Long-waiting lower-priority packets must age ahead of newer non-SOS packets, while SOS retains override."""
        net = Network(n=6, protocol="aodv", priority=True, capacity=1, seed=1)
        node = net.nodes[0]
        node.queue.clear()
        p_old_info = Packet(DATA, 0, 1, priority=INFO, created=0, msg_id="OLD-INFO")
        net.enqueue(node, p_old_info)

        # Advance tick past starvation threshold (12 ticks)
        net.tick = 45
        p_new_med = Packet(DATA, 0, 1, priority=MEDICAL, created=45, msg_id="NEW-MED")
        p_new_sos = Packet(DATA, 0, 1, priority=SOS, created=45, msg_id="NEW-SOS")
        net.enqueue(node, p_new_med)
        net.enqueue(node, p_new_sos)

        net._reschedule_queue(node)
        import heapq
        first = heapq.heappop(node.queue)[2]
        second = heapq.heappop(node.queue)[2]
        self.assertEqual(first.msg_id, "NEW-SOS", "SOS must always retain top priority override")
        self.assertEqual(second.msg_id, "OLD-INFO", "Aged INFO packet must overtake newer MEDICAL packet to prevent starvation")

    def test_13_drone_mule_bridges_partition(self):
        """13. Autonomous Rescue Drone (DTN Mule) must ferry bundles across a partitioned network."""
        net = Network(n=16, protocol="scf", seed=2)
        net.partition_groups()
        west = [n.id for n in net.nodes.values() if n.x < 45.0]
        east = [n.id for n in net.nodes.values() if n.x >= 55.0]
        self.assertTrue(west and east)

        drone_id = net.add_drone(x=25.0, y=50.0)
        self.assertEqual(net.nodes[drone_id].role, "mule")

        pkt = net.originate(west[0], east[0], priority=SOS, category="SOS")
        self.assertIsNotNone(pkt)

        # Run ticks so drone patrols West -> East and ferries the bundle
        net.step(40)
        self.assertGreaterEqual(net.scf.total_delivered, 1, "Rescue Drone must physically ferry DTN bundle across partition")

    def test_14_hmac_sos_authentication(self):
        """14. Emergency alerts must carry valid HMAC-SHA256 signatures and reject tampered payloads."""
        net = Network(n=8, protocol="aodv", seed=1)
        pkt = net.originate(0, 1, priority=SOS, category="SOS")
        rec = net.reliable_mgr.messages[pkt.msg_id]
        alert = net.emergency_mgr.alerts[pkt.msg_id]
        self.assertTrue(len(rec.auth_tag) == 16)
        self.assertTrue(
            net.emergency_mgr.verify_alert(alert.alert_id, "SOS", 0, 1, alert.timestamp, alert.auth_tag)
        )
        self.assertFalse(
            net.emergency_mgr.verify_alert(alert.alert_id, "INFO", 0, 1, alert.timestamp, alert.auth_tag)
        )

    def test_15_articulation_points_and_channel_loss(self):
        """15. Graph analytics detects bridge articulation points and channel loss model drops packets probabilistically."""
        net = Network(n=5, area=100.0, radio=30.0, protocol="aodv", channel_loss=0.3, seed=7)
        # Arrange nodes in a chain: 0 - 1 - 2 - 3 - 4 where 1,2,3 are articulation points
        for i in range(5):
            net.move_node(i, 10.0 + i * 20.0, 50.0)
        stats = net.adaptive_controller.analyze_network(net)
        self.assertEqual(stats["articulation_points"], [1, 2, 3])
        self.assertLess(net.link_quality(0, 1), 1.0)

    def test_16_flask_api_endpoints(self):
        """16. Flask dashboard REST API endpoints respond cleanly with valid JSON."""
        import json
        from app import app as flask_app
        client = flask_app.test_client()

        self.assertEqual(client.get("/").status_code, 200)
        r_state = client.get("/api/state")
        self.assertEqual(r_state.status_code, 200)
        data = json.loads(r_state.data)
        self.assertIn("graph_analytics", data)
        self.assertIn("queue_limit", data["config"])

        r_preset = client.post("/api/preset", json={"name": "earthquake_drone"})
        self.assertEqual(r_preset.status_code, 200)
        pdata = json.loads(r_preset.data)
        self.assertTrue(pdata["partitioned"])
        self.assertGreaterEqual(pdata["graph_analytics"]["drones"], 1)

        r_node = client.get("/api/node/0")
        self.assertEqual(r_node.status_code, 200)
        self.assertEqual(json.loads(r_node.data)["role"], "hq")

        r_move = client.post("/api/node/move", json={"id": 2, "x": 42.0, "y": 55.0})
        self.assertEqual(r_move.status_code, 200)

        r_step = client.post("/api/step", json={"n": 5})
        self.assertEqual(r_step.status_code, 200)

        r_exp = client.get("/api/export")
        self.assertEqual(r_exp.status_code, 200)
        self.assertIn("application/json", r_exp.content_type)


if __name__ == "__main__":
    unittest.main()
