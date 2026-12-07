# RescueNet 2.0 – Demonstration & Viva Presentation Guide

This guide walks through demonstrating **RescueNet 2.0: Intelligent, Energy-Aware and Fault-Tolerant Emergency Communication Network** during evaluation or viva.

---

## 1. Quick Start (1 Minute)

```bash
# Ensure you are in the project folder
cd rescuenet

# Install dependencies (Python 3.10+)
pip install -r requirements.txt

# Run unit tests to prove correctness
python -m unittest tests/test_rescuenet.py

# Launch the monitoring dashboard
python app.py
```
Open your browser to: **http://127.0.0.1:5000**

---

## 2. 7-Minute Comprehensive Walkthrough

### Part 1: Motivation & System Architecture (1 min)
* **Problem**: In post-disaster scenarios (earthquakes, tsunamis), cellular infrastructure is wiped out. Battery power is scarce, physical partitions isolate survivor pockets, and network congestion easily starves life-critical emergency messages.
* **RescueNet 2.0 Solution**: Show `docs/architecture.png` and explain the modular architecture: Smart SOS $\to$ Reliable Delivery $\to$ Starvation-Free Scheduler $\to$ Adaptive Routing $\to$ Store-Carry-Forward (DTN) $\to$ Energy-Aware Route Metric.

### Part 2: Live Dashboard & Geographical Rescue Map (1.5 min)
* Open the dashboard at `http://127.0.0.1:5000`.
* Point out the **Overview Cards** (Total Nodes, Active, Failed, PDR, Avg Battery %, DTN Buffered, ACKs Confirmed).
* Toggle between **Topology Canvas** and **Geographical Rescue Map**:
  * Point to Nodes 0 and 1 with gold stars (Designated Rescue HQ & Field Hospital).
  * Show the simulated GPS coordinates (e.g. Kathmandu Valley disaster reference).
  * Click on any node to open the **Node Inspection Modal**: shows Battery %, Status, Queue, DTN Buffer, and Neighbors.
  * Click "Simulate Failure" to kill the node, then "Recharge" to restore it.

### Part 3: Reliable Message Delivery & End-to-End ACKs (1 min)
* Scroll down to the **Message History Table**.
* Click **Send SOS Alert** or use the Dispatch panel to send a `MEDICAL` message from Node 5 to Node 25.
* Step the simulation (+10 ticks):
  * Show the status transition: `In Transit` $\to$ `Delivered`.
  * Highlight the **ACKs Confirmed** counter incrementing and the route hop path displayed in the table.
  * Explain: "If an intermediate node fails, RescueNet retransmits up to 3 times before timing out, and duplicate packets arriving at the destination are suppressed to save energy while returning an ACK."

### Part 4: Store-Carry-Forward (DTN) Partition Bridging (1.5 min)
* Click **Partition Network** button:
  * A purple dotted partition barrier splits the network into isolated West and East clusters.
  * The top status pill turns to `PARTITIONED`, and the Adaptive Controller automatically detects the partition and switches strategy to `SCF` (Store-Carry-Forward).
* Send a message from a West node (left) to an East node (right).
* Point to the **DTN Buffered** counter: the bundle is safely stored in the node's delay-tolerant buffer instead of being dropped.
* Click **Reconnect Groups**:
  * Connectivity is restored. Step +10 ticks.
  * Show the buffered bundle being opportunistically forwarded across the restored links and successfully delivered!
  * Mention: "In benchmark Scenario S5, standard AODV drops to 62.8% PDR during partitions, whereas RescueNet 2.0 Store-Carry-Forward reaches 92.8% overall PDR and 96.6% SOS PDR."

### Part 5: Energy-Aware Routing & Battery Management (1 min)
* Direct attention to the **Energy & Battery Monitoring** panel.
* Show the Average Network Battery bar and individual node battery rings (Green $\to$ Amber $\to$ Red).
* Explain: "Every transmission, reception, and forward consumes battery. Standard shortest-path algorithms drain intermediate bridge nodes until they die. RescueNet 2.0 uses an Energy-Aware Route Metric that penalizes nodes below 20% battery, steering traffic across healthier nodes to maximize network lifetime."

### Part 6: Congestion Management & Starvation Prevention (1 min)
* Show the **Congestion Monitoring** panel (Normal / Elevated / Congested status).
* Explain the **Starvation Prevention Aging Mechanism**:
  * Routine messages (`INFO`, `FOOD AND WATER`) that wait longer than 12 ticks receive gradual priority boosts so they are never starved forever.
  * However, life-critical `SOS` messages retain an emergency override at key 0.0, ensuring emergency calls are never delayed.
* Conclude by showing the 5 benchmark charts in `results/`.

---

## 3. High-Value Viva Questions & Answers

* **Q1: Why did you choose Store-Carry-Forward (DTN) over standard MANET routing?**
  * *Answer*: Standard MANET protocols like AODV or DSR assume that an end-to-end path exists at the moment of packet transmission. In disaster zones, physical destruction splits the network into isolated partitions. Store-Carry-Forward buffers bundles locally and opportunistically forwards them when mobile nodes or field teams bridge the partition, preventing massive packet loss.

* **Q2: How does RescueNet 2.0 prevent duplicate deliveries in reliable transmission?**
  * *Answer*: Each message has a unique message ID (`MSG-xxxx`). Destinations track received message IDs. If a duplicate packet arrives (e.g. because the first ACK was delayed or lost), the destination discards the duplicate payload without delivering it twice to the application layer, but re-sends the ACK back to the source to silence retransmission attempts.

* **Q3: How does the Adaptive Routing Controller decide which protocol to use?**
  * *Answer*: The controller monitors network conditions dynamically every 5 ticks. It runs a BFS component analysis: if connected components $> 1$, it switches to `SCF`. If node mobility exceeds $1.5$ or node failure rate exceeds $35\%$, it switches to `Flooding` for high multi-path redundancy. Otherwise, it selects `AODV` for minimal control overhead.

* **Q4: How does energy-aware routing balance load without causing route oscillations?**
  * *Answer*: The cost metric combines hop count with a continuous inverse battery penalty ($20 / \text{Battery}\%$) plus a steep barrier penalty for nodes below the 20% critical threshold. This smoothly guides route discovery around depleted nodes without thrashing healthy paths.

* **Q5: How does your starvation prevention mechanism work?**
  * *Answer*: Pure priority queuing completely starves lower-priority packets under heavy emergency loads. RescueNet 2.0 uses age-based priority reduction: packets waiting in queue longer than 12 ticks have their scheduling key reduced by 0.15 per tick, down to a lower bound of 0.1. Because SOS messages are locked at key 0.0, SOS always has priority, but aged lower-priority packets are serviced before newer low-priority traffic.
