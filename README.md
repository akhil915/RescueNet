# RescueNet 3.0 – Autonomous, Energy-Aware & Fault-Tolerant Emergency Communication Network

**Public demo:** [rescuenet-mdw5.onrender.com](https://rescuenet-mdw5.onrender.com) · [GitHub source](https://github.com/akhil915/RescueNet)

RescueNet 3.0 is an advanced, discrete-time simulation and live command-center platform designed for post-disaster emergency ad-hoc networks (MANET / DTN). In catastrophic scenarios where cellular towers, power grids, and central routers are destroyed, RescueNet 3.0 provides an autonomous, resilient mesh communication system featuring an **Autonomous Rescue Drone (DTN Data Mule)**, **Tarjan Bridge/Articulation Analytics**, **HMAC-SHA256 SOS Integrity**, **Distance-Based Wireless Channel Noise**, and a **Live Drag-and-Drop Command Center**.

## Field Operations Workspace

The default page (`http://127.0.0.1:5000/`) is a local incident and responder tracking board. It supports field reports with optional GPS coordinates, priority and triage status, responder-unit assignments, a timestamped activity history, a map, and CSV exports. Its SQLite data persists in `rescuenet/instance/field_ops.sqlite3` (override the path with `RESCUENET_FIELD_DB`). The network simulator remains available at `http://127.0.0.1:5000/simulator`.

This workspace is a **local coordination aid, not an emergency dispatch service**. It does not verify reports, notify responders, or contact emergency services. Use the official emergency number and your organization’s incident plan for real incidents. The operator dashboard is restricted to loopback connections because it has no sign-in or multi-user access control. Avoid entering names, phone numbers, or sensitive medical details. Back up exported incident and activity CSV files securely.

### Optional phone location sharing

The phone-sharing page uses the participant’s own browser Geolocation API. A participant must open a one-time invite, enter a callsign, grant the browser permission, and explicitly start sharing. Updates are sent while the page is visible; there is no background tracking or phone-number lookup. Each invite expires within 1–12 hours, can be revoked by either side, and stores only the latest point. Stopping or expiry deletes that point; callsign and invite metadata are purged within 30 days. Device coordinates and reported accuracy are not independently verified.

Remote phones need an HTTPS address that reaches this same app. The default `127.0.0.1` server is local-only and cannot receive a phone’s GPS over the network. Configure `RESCUENET_PUBLIC_URL` with the HTTPS origin (no path), and use a trusted TLS reverse proxy; set `RESCUENET_TRUST_PROXY=1` only when that proxy replaces the forwarded host/protocol headers. Keep the operator board on the server computer because it has no login. On a hosted service, also set `RESCUENET_FIELD_DB` to persistent storage. Do not publish or forward invite links beyond their intended participants.

PowerShell configuration before starting the app:

```powershell
$env:RESCUENET_PUBLIC_URL = "https://your-rescuenet-host.example"
$env:RESCUENET_TRUST_PROXY = "1" # only behind your trusted HTTPS reverse proxy
python app.py
```

---

## 1. System Architecture

```mermaid
flowchart TD
    subgraph UI["Flask Dashboard & Geographical Visualization"]
        Dash["Modern Monitoring UI (index.html)"]
        Geo["Geographical Rescue Map (Leaflet / OSM)"]
        CanvasView["Canvas Topology & Route Animator"]
    end

    subgraph Core["RescueNet 2.0 Simulation Core (simulator.py)"]
        NetEng["Discrete Tick Simulation Engine"]
        Nodes["MANET Nodes & Wireless Channel Propagation"]
    end

    subgraph Modules["Modular Subsystems"]
        RelDel["Reliable Delivery (reliable_delivery.py)<br/>• Unique Message IDs<br/>• End-to-End ACKs<br/>• Retransmissions & TTL Expiry<br/>• Duplicate Detection"]
        SCF["Store-Carry-Forward (store_carry_forward.py)<br/>• DTN Message Buffering<br/>• Network Partition Bridging<br/>• Priority Eviction (SOS Safe)<br/>• Opportunistic Encounters"]
        Energy["Energy Management (energy_manager.py)<br/>• Battery State Tracking (0-100%)<br/>• Tx/Rx/Fwd Energy Costs<br/>• Energy-Aware Route Metric<br/>• Node Depletion & Recharge"]
        Adaptive["Adaptive Controller (adaptive_routing.py)<br/>• Partition & Churn Detection<br/>• Mobility & Failure Sensing<br/>• Strategy Selection & Rationale"]
        SOS["Smart SOS System (emergency_manager.py)<br/>• 6 Disaster Categories<br/>• Simulated GPS Coordinates<br/>• Urgent SOS Precedence"]
        Congestion["Congestion Manager (congestion_manager.py)<br/>• Queue Occupancy & Wait Times<br/>• Starvation Prevention Aging<br/>• Deflection & Flow Warnings"]
    end

    Dash <--> NetEng
    Geo <--> NetEng
    NetEng --> RelDel
    NetEng --> SCF
    NetEng --> Energy
    NetEng --> Adaptive
    NetEng --> SOS
    NetEng --> Congestion
```

---

## 2. Key Features

### Feature 1: Reliable Message Delivery
* **Unique Message Identification**: Every dispatched message receives a globally tracked identifier (e.g., `MSG-1001`).
* **End-to-End Acknowledgements (ACK)**: Destination nodes generate unicast `ACK` packets returning to the source upon receipt.
* **Delivery Status Lifecycle**: Full tracking across `Pending` $\to$ `In Transit` $\to$ `Delivered`, with transition to `Failed` or `Expired` upon timeout or TTL expiry.
* **Automatic Retransmissions**: Configurable ACK timeout (default 12 ticks) with up to 3 retransmissions.
* **Duplicate Message Suppression**: Destination caches delivered message IDs to prevent redundant processing while returning duplicate ACKs to stop unnecessary retransmissions.
* **TTL-Based Expiration**: Messages automatically expire after their Time-To-Live, freeing network buffers.

### Feature 2: Store-Carry-Forward (DTN) Communication
* **Delay-Tolerant Networking (DTN)**: When destination nodes are unreachable due to physical network partitions, packets are buffered in local DTN queues rather than dropped.
* **Partition Resilience**: Demonstrates delivery of messages across disconnected network clusters once physical connectivity is restored or bridged.
* **Priority-Aware Buffer Eviction**: When buffers reach capacity, life-critical `SOS` messages are strictly protected; lowest-priority messages are evicted first.
* **Loop Prevention**: Bundles track visited node lists and maximum replica/hop limits to eliminate forwarding loops.

### Feature 3: Energy-Aware Routing & Battery Management
* **Individual Battery Tracking**: Every node tracks residual energy (0.0% to 100.0%).
* **Realistic Energy Costs**: Energy is consumed during transmission ($E_{\text{tx}} = 0.15\%$), reception ($E_{\text{rx}} = 0.05\%$), and forwarding ($E_{\text{fwd}} = 0.08\%$).
* **Energy-Aware Route Cost Function**:
  $$Cost(route) = \sum_{v \in route} \left( 1.0 + \frac{20.0}{\max(\text{Battery}(v), 1.0)} + \text{Penalty}_{\text{crit}}(v) + 0.4 \cdot \text{Queue}(v) \right)$$
* **Avoidance of Critically Low Nodes**: Paths traversing nodes below 20% battery incur severe cost penalties, steering traffic toward healthier nodes.
* **Depletion & Recovery**: Depleted nodes (0.0% battery) automatically deactivate; field recovery and solar recharge commands revive them.

### Feature 4: Adaptive Routing Controller
* **Real-Time Network Sensing**: Analyzes connected component counts, node failure ratios, network density (links/node), and mobility speed.
* **Dynamic Protocol Selection**:
  * **AODV-style**: Selected for stable, connected mesh topologies with low overhead.
  * **Store-Carry-Forward (SCF)**: Selected when network partitions or isolated clusters are detected.
  * **Controlled Flooding**: Selected during high mobility churn ($>1.5$) or heavy node casualty rates ($>35\%$ failure).
* **Transparent Rationale Logging**: Every protocol selection includes a clear human-readable explanation displayed live on the dashboard.
* **Manual Override**: Operators can enforce fixed protocol modes or enable automatic adaptation.

### Feature 5: Smart SOS Alert System
* **Six Disaster Emergency Categories**:
  1. `SOS` (Priority 0 – Highest, Search & Rescue)
  2. `MEDICAL` (Priority 1 – Trauma Triage)
  3. `TRAPPED PERSON` (Priority 2 – Structural Collapse Localization)
  4. `RESCUE REQUEST` (Priority 3 – Evacuation Transport)
  5. `FOOD AND WATER` (Priority 4 – Humanitarian Rations)
  6. `GENERAL INFORMATION` (Priority 5 – Situation Reports)
* **Simulated GPS Coordinates**: Automatically maps simulation grid $(x, y)$ coordinates to real-world disaster reference coordinates (Kathmandu Valley), clearly labeled `[SIMULATED GPS]`.
* **Prominent Alert Feeds**: Active SOS alerts trigger top-level flashing emergency banners and incident log entries.

### Feature 6: Geographical Rescue Map & Interactive Dashboard
* **Dual Visualization Views**:
  * **Interactive Topology Canvas**: Real-time rendering of wireless links, node states, queue occupancy halos, battery rings, and animated message paths.
  * **Geographical Rescue Map**: Integrated Leaflet.js with OpenStreetMap tiles displaying simulated GPS disaster locations, rescue headquarters markers, and live status popups.
* **Offline Fallback Guarantee**: Does not require paid API keys. If internet access is unavailable, the system operates completely offline using the interactive canvas view.
* **Interactive Node Inspection**: Click any node to inspect ID, role, battery %, queue occupancy, DTN buffer count, neighbors, and simulated GPS coordinates, with quick buttons to simulate failure or recharge.
* **National Response Hierarchy (`/hierarchy`)**: An administrator node connects to four regional command roots (North, South, East, West), which control 36 state/UT nodes, simulated local rescue relays, and settlement points. It reads hazard and settlement data from the adjacent SIH26191 Multi-Hazard API, draws shortest-path simulated alerts on the map, and can simulate node failure and rerouting. The map uses OpenStreetMap tiles with visible attribution; the hierarchy, relays, and message delivery are planning/demo data, not verified government infrastructure or live SMS/LoRa service.

### Feature 7: Network Congestion Detection & Starvation Prevention
* **Congestion Classification**: Real-time evaluation of queue occupancy and waiting times into `NORMAL`, `ELEVATED`, or `CONGESTED` states.
* **Starvation Prevention Aging**: Non-SOS messages waiting longer than 12 ticks are dynamically re-scored in node transmission queues, ensuring normal traffic is serviced while strictly maintaining SOS emergency override.

### Feature 8: Autonomous Rescue Drone (DTN Data Mule), Graph Analytics & SOS Security
* **Autonomous Rescue Drone (`role="mule"`)**: Patrols across disconnected West/East disaster sectors, physically carrying Store-Carry-Forward DTN bundles across permanent partition barriers to Rescue HQ.
* **Tarjan Articulation Point Detection**: Identifies critical single-point-of-failure bridge nodes in real time and highlights them on the topology canvas.
* **Cryptographic SOS Integrity**: Signs every emergency alert with an HMAC-SHA256 authentication tag (`auth_tag`) and verifies payload integrity.
* **Wireless Channel Noise Model**: Configurable `channel_loss` simulates distance-dependent RF attenuation and interference drops.
* **Interactive Command Center**: Drag-and-drop node repositioning, 1-click Disaster Scenario Presets, deep Node Inspector (routing table + queue + DTN bundles), S1–S9 Benchmark Modal, and JSON report export.

---

## 3. Installation & Setup

RescueNet 2.0 requires Python 3.10+ (tested on Python 3.12 and Python 3.14).

```bash
# 1. Clone or navigate to the repository
cd rescuenet

# 2. Install dependencies
pip install -r requirements.txt
```

### Dependencies (`requirements.txt`)
* `flask>=3.0` – Dashboard REST API and web server
* `matplotlib>=3.8` – Experimental performance visualization and chart generation

---

## 4. Running the Application

### A. Web Monitoring Dashboard
Start the Flask dashboard:
```bash
python app.py
```
The local Field Operations board opens at:
```
http://127.0.0.1:5000
```
The network simulation dashboard remains at `http://127.0.0.1:5000/simulator`.

### Public read-only demo

The Render site runs the existing Field Operations workspace as a public preview with connected risk assessments, plus the existing national response map and mesh simulator. Incident, responder, participant-session, and phone actions remain unavailable publicly; the network and route controls affect only the in-memory simulator. Current Open-Meteo weather appears only when the upstream location detail route responds; risk assessments remain available from the upstream locations endpoint. The supplemental `/demo` page provides a read-only map. Render's free service uses an ephemeral filesystem and is not an operational dispatch system; do not enter incident or participant data.

For a Render Web Service, build with `pip install -r requirements.txt` and start with `gunicorn --chdir rescuenet --bind 0.0.0.0:$PORT --workers 1 --threads 4 app:app`. Set `RESCUENET_PUBLIC_DEMO=1`, `MULTIHAZARD_API_URL=https://multi-hazard-api-akhil915.onrender.com`, and `RESCUENET_HAZARD_REFRESH_SECONDS=86400`.

### Scheduled live-weather refresh and route simulation

The field board refreshes hazard assessments from `MULTIHAZARD_API_URL` (default: `https://multi-hazard-api-akhil915.onrender.com`) once per day. The upstream locations endpoint supplies risk scores and sample settlement coordinates; its per-location detail endpoint supplies current Open-Meteo model weather when available. The public preview uses the fast risk-assessment feed and skips the detail endpoint. Shelter records are still sample data. Each connected High or Critical assessment gets one daily simulated route through RescueNet to its nearest relay. These route traces never send a phone message. Use **Refresh hazard feed** for an immediate sync, or set `RESCUENET_HAZARD_REFRESH_SECONDS` to a value of at least 900 seconds to change the scheduled interval.

### Connected field-report to mesh simulation workflow
1. Create a field report and select it from the incident queue.
2. Review it and set its status to **Triaged** (or assign a local responder unit).
3. In **Emergency mesh handoff**, choose an active simulated field node and send the summary to command-post node 0.
4. Open **Network simulator** and advance simulation ticks. Follow the generated `MSG-...` packet through the topology, reliable-delivery status, route, and ACK.
5. Return to the report detail to see the linked message status and route refresh automatically. The message ID and transmission are also recorded in the report activity history and activity CSV.

See [sample demo output](docs/sample_demo_output.md) for an example report, simulated handoff, and delivery result.

This link is an integration between the incident workflow and the **in-memory network model**. The mesh packet contains the report ID, priority/category, landmark text, and a short assistance summary. It excludes report coordinates and opt-in phone-location data. Simulator node coordinates are synthetic. Reports must be triaged before transmission. Resetting or restarting the simulator clears its in-memory delivery history; the local incident record retains the message ID and marks its simulator details unavailable.

Field reports, responder assignments, and the link to each simulator transmission are stored in `rescuenet/instance/field_ops.sqlite3`. Use the board’s **Export incidents CSV** and **Export activity log** links for local records. Set `RESCUENET_FIELD_DB` before starting the app to choose another database path. The Field Operations routes intentionally reject non-local clients because this prototype has no operator authentication, multi-user access control, high availability, or production security review. Do not expose it to a shared network or the public internet. It does not contact emergency services or provide verified dispatch. Government or emergency-service use requires agency review, security engineering, validated operational procedures, and integration with authorized communications systems.

### B. Running Automated Unit Tests
RescueNet 3.0 includes a comprehensive test suite validating all 16 core and advanced requirements:
```bash
python run_tests.py
```
Expected output:
```
................
Ran 16 tests in 0.450s
OK
```

### C. Running Scenario Benchmarks (S1 – S9)
Run the automated scenario evaluation suite across 5 random seeds:
```bash
python run_scenarios.py
```
This generates:
* `results/results.csv` – Raw numerical metrics across all scenarios
* `results/results.md` – Formatted markdown benchmark comparison table
* `results/*.png` – 6 comparative performance charts

---

## 5. Experimental Evaluation & Performance Comparison

The experimental evaluation tests Scenarios S1 through S9 averaged across 5 random seeds:

| Scenario | Protocol | Priority | PDR (%) | SOS PDR (%) | Overhead (tx/del) | Avg Delay (ticks) | Network Lifetime | Depleted Nodes |
|---|---|---|---|---|---|---|---|---|
| **S1 Normal Network** | Flood | On | 70.4% | 72.3% | 86.78 | 5.70 | 69.2 | 16.0 |
| **S1 Normal Network** | AODV | On | 88.5% | 95.2% | 17.98 | 6.13 | 261.4 | 2.0 |
| **S2 Failure & Recovery** | Flood | On | 73.5% | 75.3% | 83.61 | 5.58 | 69.2 | 13.8 |
| **S2 Failure & Recovery** | AODV | On | 84.4% | 87.4% | 19.34 | 5.18 | 229.6 | 2.8 |
| **S3 Congestion** | AODV | Off (FIFO) | 25.2% | 25.8% | 9.80 | 24.84 | 257.2 | 1.4 |
| **S3 Congestion** | AODV | On (Priority) | 14.8% | **71.5%** | 15.47 | 19.50 | 290.0 | 0.4 |
| **S4 Mobile Nodes** | Flood | On | 75.6% | 78.4% | 78.39 | 4.84 | 72.4 | 17.4 |
| **S4 Mobile Nodes** | AODV | On | 64.1% | 74.7% | 55.35 | 15.48 | 172.2 | 6.6 |
| **S5 Network Partition** | AODV (No SCF) | On | 72.2% | 73.9% | 30.16 | 8.23 | 212.2 | 2.2 |
| **S5 Network Partition** | **SCF (DTN)** | On | **91.1%** | **95.1%** | **20.74** | 7.68 | **241.6** | **0.6** |
| **S6 Energy-Aware** | AODV (Standard) | On | 48.7% | 80.6% | 25.32 | 18.55 | 179.8 | 4.8 |
| **S6 Energy-Aware** | AODV (Energy) | On | 48.3% | 73.9% | 26.25 | 17.68 | **183.4** | 5.4 |
| **S7 Dynamic Churn** | Static AODV | On | 56.6% | 67.5% | 55.97 | 16.17 | 178.2 | 7.4 |
| **S7 Dynamic Churn** | **Adaptive (AUTO)** | On | **84.3%** | **95.9%** | **33.04** | 9.65 | **195.2** | **4.4** |
| **S8 Reliable Delivery** | AODV (No Retry) | On | 81.2% | 86.3% | 12.82 | 7.25 | 229.4 | 1.0 |
| **S8 Reliable Delivery** | AODV (ACK On) | On | 69.0% | 82.8% | 21.17 | 7.76 | 192.2 | 2.8 |
| **S9 Permanent Partition** | SCF (No Drone) | On | 37.2% | 45.9% | 17.48 | 5.10 | 260.0 | 0.0 |
| **S9 Permanent Partition** | **SCF + Rescue Drone** | On | **89.5%** | **91.5%** | 21.67 | 11.84 | 254.0 | 0.2 |

### Key Benchmark Takeaways
1. **Autonomous Drone Bridging (S9)**: Under a permanent West/East partition where clusters never reconnect, SCF alone only delivers intra-cluster traffic (**37.2% PDR**, **45.9% SOS**). Deploying a single patrolling Rescue Drone (DTN Data Mule) raises delivery to **89.5% overall PDR** and **91.5% SOS PDR**.
2. **Partition Recovery (S5)**: In disconnected topologies, standard AODV drops unroutable packets (72.2% PDR). Store-Carry-Forward (SCF) buffers bundles and achieves **91.1% overall PDR** and **95.1% SOS PDR** upon reconnection.
3. **Dynamic Adaptation (S7)**: Under rapid mobility and partition transitions, static AODV degrades to 56.6% PDR with heavy overhead (55.97). The Adaptive Controller detects conditions in real time, switching to SCF and controlled flooding to reach **84.3% PDR** and **95.9% SOS PDR**.
4. **Emergency Precedence (S3)**: During extreme congestion, RescueNet priority queues preserve **71.5% of life-saving SOS messages**, compared to only 25.8% under standard FIFO.

---

## 6. Code Organization

```
rescuenet/
├── app.py                      # Flask backend & REST API endpoints
├── simulator.py                # Discrete-time MANET / DTN network engine
├── reliable_delivery.py        # Reliable delivery: unique IDs, ACKs, retries, TTL
├── store_carry_forward.py      # DTN Store-Carry-Forward buffers & opportunistic forwarding
├── energy_manager.py           # Battery tracking, Tx/Rx consumption, route cost metric
├── adaptive_routing.py         # Network condition analysis & dynamic protocol controller
├── emergency_manager.py        # 6 disaster categories, simulated GPS coords, alert feeds
├── congestion_manager.py       # Queue threshold monitoring & starvation prevention aging
├── run_scenarios.py            # Automated evaluation suite (S1 - S8) & chart generation
├── requirements.txt            # Project dependencies (flask, matplotlib)
├── tests/
│   └── test_rescuenet.py       # Automated unit tests validating all 10 core requirements
├── templates/
│   └── index.html              # Responsive monitoring dashboard with Leaflet & Canvas
├── results/
│   ├── results.csv             # Raw benchmark data across 5 seeds
│   ├── results.md              # Markdown benchmark table
│   ├── flood_vs_aodv.png       # PDR & overhead comparison chart
│   ├── priority_congestion.png # Congestion delivery by emergency category chart
│   ├── scf_partition_delivery.png # DTN partition recovery chart
│   ├── energy_lifetime_comparison.png # Energy routing & lifetime chart
│   └── adaptive_comparison.png # Adaptive controller vs static AODV chart
└── docs/
    ├── architecture.png        # System architecture diagram
    └── make_diagram.py         # Script to regenerate architecture diagram
```

---

## 7. Limitations & Future Enhancements

* **Radio Propagation Model**: The simulator utilizes a unit disk radio range model with discrete tick propagation. Future versions could integrate log-distance path loss, Rayleigh fading, and 802.11 CSMA/CA MAC layer backoff.
* **Geographical Routing**: Currently, Store-Carry-Forward uses opportunistic encounter replication. Integrating GPSR (Greedy Perimeter Stateless Routing) or PRoPHET delivery predictability vectors could further optimize bundle transit times.
* **Cryptographic Authentication**: Future upgrades can introduce lightweight public-key signatures (e.g. Ed25519) on SOS alerts to prevent spoofed emergency dispatches in hostile disaster zones.
