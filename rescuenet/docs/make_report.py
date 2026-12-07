import csv
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT

rows = list(csv.DictReader(open("results/results.csv")))
def R(sc, proto, pri="on"):
    return next(r for r in rows if r["scenario"].startswith(sc) and r["protocol"] == proto and r["priority"] == pri)
s1f, s1a = R("S1", "flood"), R("S1", "aodv")
s2f, s2a = R("S2", "flood"), R("S2", "aodv")
s3off, s3on = R("S3", "aodv", "off"), R("S3", "aodv", "on")
s4f, s4a = R("S4", "flood"), R("S4", "aodv")

d = Document()
st = d.styles["Normal"]; st.font.name = "Calibri"; st.font.size = Pt(11)
for sec in d.sections:
    sec.left_margin = sec.right_margin = Inches(1); sec.top_margin = sec.bottom_margin = Inches(0.9)

def H(t, l=1): d.add_heading(t, level=l)
def P(t, bold=False, italic=False):
    p = d.add_paragraph(); r = p.add_run(t); r.bold = bold; r.italic = italic; return p
def B(t): d.add_paragraph(t, style="List Bullet")
def N(t): d.add_paragraph(t, style="List Number")
def table(header, data, widths=None):
    t = d.add_table(rows=1, cols=len(header)); t.style = "Light Grid Accent 1"; t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]; c.text = ""; run = c.paragraphs[0].add_run(h); run.bold = True; run.font.size = Pt(9)
    for row in data:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""; cells[i].paragraphs[0].add_run(str(v)).font.size = Pt(9)
    d.add_paragraph()

t = d.add_paragraph(); t.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = t.add_run("Vasavi College of Engineering (Autonomous), Hyderabad\nDepartment of Information Technology\nB.E. V Semester (2026-2027) - Computer Networks Course-Based Project"); r.font.size = Pt(11); r.bold = True
t = d.add_paragraph(); t.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = t.add_run("RescueNet: A Fault-Tolerant, Priority-Aware Emergency Communication Network for Post-Disaster Scenarios"); r.font.size = Pt(18); r.bold = True
t = d.add_paragraph(); t.alignment = WD_ALIGN_PARAGRAPH.CENTER
t.add_run("Abstract and System Design Report (with baseline and full implementation results)").italic = True
P("Team members: [Name 1 - Roll No.]   [Name 2 - Roll No.]   [Name 3 - Roll No.]      Batch: [1 / 2]", bold=True)

H("1. Abstract")
P("After earthquakes, floods and cyclones, cellular towers and internet backhaul are often damaged or overloaded, "
  "yet rescuers and victims most need to exchange messages. RescueNet addresses this by modelling a mobile ad-hoc network (MANET) "
  "in which every device forwards traffic for others, so that communication continues without any fixed infrastructure. "
  "The project builds a discrete-time network simulator with two routing modes - a flooding baseline and an AODV-style on-demand routing "
  "protocol (route request, route reply, route error, route table with expiry, precursor lists and local repair) - together with "
  "priority scheduling that gives SOS messages precedence over medical and informational traffic, and a Flask-based monitoring dashboard "
  "that shows the live topology, injected node failures, and performance metrics.")
P(f"The system was evaluated over four scenarios and five random topologies each. In a healthy 30-node network, AODV-style routing matched the "
  f"delivery ratio of flooding ({s1a['pdr']}% vs {s1f['pdr']}%) using about "
  f"{float(s1f['overhead'])/float(s1a['overhead']):.1f} times fewer transmissions per delivered message ({s1a['overhead']} vs {s1f['overhead']}). Under heavy congestion, priority scheduling raised the SOS delivery ratio "
  f"from {s3off['pdr_SOS']}% to {s3on['pdr_SOS']}% and cut SOS delay from {s3off['delay_SOS']} to {s3on['delay_SOS']} ticks. "
  f"After 20% of nodes failed, routes were rediscovered in about {s2a['avg_recovery']} ticks on average. Under strong node mobility the AODV-style protocol lost to flooding "
  f"({s4a['pdr']}% vs {s4f['pdr']}%), which is reported honestly as a limitation and a target for optimisation.")
P("Keywords: MANET, AODV, flooding, emergency communication, priority queueing, fault tolerance, network simulation.", italic=True)

H("2. Problem statement")
P("Design and implement a communication system for a post-disaster area where fixed network infrastructure is unavailable. The system must (i) deliver "
  "messages across multiple hops between survivors, responders and command posts, (ii) keep working when nodes fail or move, (iii) ensure that life-critical "
  "SOS messages are not delayed or dropped behind routine traffic when the network is congested, and (iv) expose measurable performance metrics and a live monitoring view.")
P("Note: this problem is a variant of the \"Bandwidth Monitoring and QoS Analyzer\" and network-simulation themes in the course guidelines; the title should be confirmed with the faculty reviewer.", italic=True)

H("3. Objectives")
for x in ["Model a wireless ad-hoc network with limited radio range, node failures and optional mobility.",
          "Implement a flooding baseline and an AODV-style reactive routing protocol, and compare them.",
          "Implement priority-aware queueing (SOS > MEDICAL > INFO) and quantify its benefit under congestion.",
          "Detect broken routes and recover automatically (route error propagation and local repair).",
          "Provide a web dashboard that visualises topology, failures, paths and live metrics.",
          "Evaluate with reproducible scenarios and report delivery ratio, delay, hop count, routing overhead and recovery time."]:
    B(x)

H("4. Related work and what RescueNet adds")
table(["Reference", "Used for"], [
    ["AODV, DSR, DSDV (MANET routing protocols; AODV specified in RFC 3561)", "Routing algorithm concepts: on-demand discovery versus table-driven routing"],
    ["NS-3 emergency-alert simulations", "Simulation methodology and performance evaluation practice"],
    ["MANET routing simulators", "Topology and routing demonstrations"],
    ["Epidemic routing / Delay-Tolerant Networking", "Communication under intermittent connectivity (flooding baseline is related to epidemic dissemination)"],
    ["RouteCast", "Message dissemination and routing concepts"]])
P("RescueNet adds, on top of such references: emergency-message priorities with queue eviction, explicit fault-injection and recovery measurement, "
  "side-by-side comparison of flooding and on-demand routing, and an interactive monitoring dashboard.")

H("5. System architecture")
d.add_picture("docs/architecture.png", width=Inches(6.5))
c = d.add_paragraph("Figure 1: RescueNet architecture and data pipeline."); c.alignment = WD_ALIGN_PARAGRAPH.CENTER; c.runs[0].italic = True
P("Data pipeline: messages are generated by traffic flows or manually; each node places them in a priority queue; every tick a node transmits up to its "
  "capacity; the routing engine decides the next hop (or broadcasts); the link layer delivers a packet only if the receiver is alive and within radio range; "
  "the metrics collector records every send, delivery, drop and route event; the scenario runner and the dashboard read the metrics.")

H("6. Module description")
table(["Module (file)", "Responsibility"], [
    ["Network / link layer (simulator.py)", "Node placement (retried until connected), radio range, neighbour computation, random-walk mobility, node failure and recovery"],
    ["Priority scheduler (simulator.py)", "Per-node heap keyed by class; control packets first; on overflow the lowest-priority queued packet is evicted"],
    ["Flooding baseline (simulator.py)", "Every node rebroadcasts each new data packet once (duplicate suppression by packet id)"],
    ["AODV-style routing (simulator.py)", "RREQ flooding with duplicate suppression, RREP along the reverse route, route table with expiry, precursor lists, RERR, retries (3) and discovery timeout"],
    ["Fault recovery (simulator.py)", "Detect dead next hop or out-of-range link, invalidate route, notify precursors with RERR, buffer packets, rediscover (local repair)"],
    ["Metrics (simulator.py)", "Delivery ratio (overall and per class), delay, hops, transmissions per delivery, control packets, route breaks, recovery time, drops by cause"],
    ["Dashboard (app.py, templates/index.html)", "REST API and canvas UI: live map, fail/recover nodes, send test messages, configuration, metrics and event log"],
    ["Scenario runner (run_scenarios.py)", "Runs S1-S4 over 5 seeds, writes results.csv, results.md and charts"]])

H("7. Algorithms")
H("7.1 AODV-style route discovery and maintenance", 2)
for x in ["A source with no valid route buffers the packet and broadcasts an RREQ (id, origin, destination, TTL 16).",
          "Each node that receives an RREQ for the first time installs a reverse route to the origin and either replies (if it is the destination or has a valid route) or rebroadcasts.",
          "The RREP travels back along the reverse route; every node on the way installs a forward route to the destination. The source then releases its buffered packets.",
          "Routes expire after 60 ticks without use. An unanswered RREQ is retried after 8 ticks, up to 3 attempts, after which buffered packets are dropped as no_route.",
          "When the next hop is dead or out of range, the node invalidates the route, sends an RERR to its precursors, and starts its own discovery (local repair) for the buffered packet."]:
    N(x)
H("7.2 Priority scheduling", 2)
P("Queue key: control packets = -1, SOS = 0, MEDICAL = 1, INFO = 2 (all data = 0 when priority is disabled, giving FIFO). Each tick a node transmits up to its capacity "
  "from the head of the heap. If the queue is full, the arriving packet replaces the worst queued packet only if it has strictly higher priority; otherwise it is dropped.")

H("8. Evaluation metrics")
for x in ["Packet delivery ratio (PDR), overall and per message class.", "Average end-to-end delay in ticks (one hop takes one tick), overall and for SOS.",
          "Average hop count.", "Overhead: total transmissions (data + control) per delivered message.", "Control packets transmitted (RREQ/RREP/RERR).",
          "Route breaks and average recovery time (ticks from first break of a flow to its next delivery).", "Drops by cause (queue overflow, no route, node failure, TTL)."]:
    B(x)

H("9. Experimental setup")
P("30 nodes in a 100 x 100 area, radio range 28, 300 ticks per run, 6 fixed source-destination flows, traffic mix 10% SOS / 20% MEDICAL / 70% INFO. "
  "Each result is the mean over 5 seeds (1-5). Scenarios: S1 normal network (1 message/tick, transmit capacity 3, queue 30); "
  "S2 node failure - 20% of nodes (excluding flow endpoints) fail at tick 100 and half of them recover at tick 200; "
  "S3 congestion - 8 messages/tick, capacity 1, queue 10, FIFO versus priority; S4 mobility - random-walk speed 1.5 units/tick.")

H("10. Results")
SHORT = {"S1": "S1", "S2": "S2", "S3": "S3", "S4": "S4"}
cols = ["Scenario", "Routing", "Prio.", "PDR %", "SOS PDR %", "INFO PDR %", "Delay", "SOS delay", "Tx / deliv.", "Breaks", "Recovery"]
def na(r, k): return "-" if r["protocol"] == "flood" else r[k]
data = [[SHORT[r["scenario"][:2]], r["protocol"], r["priority"], r["pdr"], r["pdr_SOS"], r["pdr_INFO"],
         r["avg_delay"], r["delay_SOS"], r["overhead"], na(r, "route_breaks"), na(r, "avg_recovery")] for r in rows]
tb = d.add_table(rows=1, cols=len(cols)); tb.style = "Light Grid Accent 1"; tb.alignment = WD_TABLE_ALIGNMENT.CENTER
tb.autofit = False
W = [1.05, 0.55, 0.45, 0.5, 0.55, 0.55, 0.5, 0.5, 0.55, 0.5, 0.6]
for i, h in enumerate(cols):
    c = tb.rows[0].cells[i]; c.width = Inches(W[i]); c.text = ""; c.paragraphs[0].add_run(h).font.size = Pt(8); c.paragraphs[0].runs[0].bold = True
for row in data:
    cells = tb.add_row().cells
    for i, v in enumerate(row):
        cells[i].width = Inches(W[i]); cells[i].text = ""; cells[i].paragraphs[0].add_run(str(v)).font.size = Pt(8)
P("S1 = normal network, S2 = node failure and recovery, S3 = congestion, S4 = mobility. Delay is in ticks; Tx / deliv. = transmissions per delivered message; Breaks and Recovery apply to AODV-style routing only (flooding keeps no routes). Prio. = priority scheduling. Means over 5 seeds.", italic=True)
d.add_picture("results/flood_vs_aodv.png", width=Inches(6.3))
c = d.add_paragraph("Figure 2: Delivery ratio and transmission overhead, flooding vs AODV-style routing."); c.alignment = WD_ALIGN_PARAGRAPH.CENTER; c.runs[0].italic = True
d.add_picture("results/priority_congestion.png", width=Inches(4.6))
c = d.add_paragraph("Figure 3: Delivery ratio by message class under congestion, FIFO versus priority scheduling."); c.alignment = WD_ALIGN_PARAGRAPH.CENTER; c.runs[0].italic = True

d.add_picture("docs/topology_failure.png", width=Inches(6.4))
c = d.add_paragraph("Figure 4: Fault recovery example (30 nodes, seed 1). Node 22 on the route 25-22-15-18-10-29 fails at tick 150; AODV-style routing detects the broken next hop and rediscovers the route 25-17-15-18-10-29. Recovery took 12 ticks in this single instance; the scenario average over 5 seeds is in the results table (S2)."); c.alignment = WD_ALIGN_PARAGRAPH.CENTER; c.runs[0].italic = True
P("A network can also be partitioned: in the same topology, node 18 is the only link between two clusters, so its failure leaves no alternative path and no routing protocol could recover. Such cases can show up as packets dropped for no_route, and they motivate the delay-tolerant extension planned for Week 12.")

H("11. Discussion")
B(f"Efficiency: with no failures, flooding and AODV-style routing deliver the same share of messages ({s1f['pdr']}%), but flooding needs {s1f['overhead']} transmissions per delivered message against {s1a['overhead']} for AODV-style routing. Flooding is robust but wastes capacity, which matters when bandwidth is scarce.")
B(f"Priority: priority scheduling does not increase total throughput ({s3off['pdr']}% vs {s3on['pdr']}%); it redistributes it. SOS delivery rises from {s3off['pdr_SOS']}% to {s3on['pdr_SOS']}% and SOS delay falls from {s3off['delay_SOS']} to {s3on['delay_SOS']} ticks, at the cost of INFO delivery ({s3off['pdr_INFO']}% to {s3on['pdr_INFO']}%). This is the intended trade-off for emergency traffic.")
B(f"Fault tolerance: after node failures, AODV-style routing reached {s2a['pdr']}% delivery with recovery in about {s2a['avg_recovery']} ticks, while flooding reached {s2f['pdr']}%. Flooding is more resilient to failures because it needs no route state, but still at about {float(s2f['overhead'])/float(s2a['overhead']):.1f} times the transmissions.")
B(f"Mobility: with fast random movement the AODV-style protocol delivered {s4a['pdr']}% against {s4f['pdr']}% for flooding, its overhead rose to {s4a['overhead']} transmissions per delivery (close to flooding's {s4f['overhead']}), and delay roughly doubled. Frequent link breaks force repeated discoveries. This is the main weakness and the main target for the optimisation phase.")

H("12. Limitations")
for x in ["This is a discrete-time simulation: AODV-style behaviour is modelled, but RFC 3561 is not implemented (no sequence numbers, hello messages or exact timers). The wireless channel is an ideal unit-disk model with no interference, collisions or signal fading.",
          "Time is measured in ticks; one hop takes one tick, so absolute delays are not milliseconds.",
          "Mobility is a simple random walk, not a disaster-specific mobility model.",
          "Results come from 5 random topologies per scenario and should be read as indicative, not statistically conclusive.",
          "A genuine wireless MANET or AODV deployment is outside the scope; ns-3 would be the next step for protocol-faithful validation."]:
    B(x)

H("13. Plan for the optimisation phase (Week 12)")
for x in ["Add destination sequence numbers and route-freshness checks to reduce stale routes under mobility.",
          "Add hello-based neighbour sensing for faster link-break detection.",
          "Add a simple delay-tolerant store-and-forward mode for partitioned networks (epidemic-style hand-over).",
          "Add message authentication (HMAC) to prevent forged SOS messages.",
          "Optionally validate the same scenarios in ns-3 using its AODV and DSDV implementations."]:
    B(x)

H("14. How to run")
P("pip install flask matplotlib\npython run_scenarios.py   (writes results/)\npython app.py   (open http://127.0.0.1:5000)")

H("15. References")
for x in ["C. Perkins, E. Belding-Royer, S. Das, \"Ad hoc On-Demand Distance Vector (AODV) Routing\", RFC 3561, IETF, 2003.",
          "D. Johnson, Y. Hu, D. Maltz, \"The Dynamic Source Routing Protocol (DSR) for Mobile Ad Hoc Networks for IPv4\", RFC 4728, IETF, 2007.",
          "C. Perkins, P. Bhagwat, \"Highly Dynamic Destination-Sequenced Distance-Vector Routing (DSDV) for Mobile Computers\", ACM SIGCOMM, 1994.",
          "A. Vahdat, D. Becker, \"Epidemic Routing for Partially-Connected Ad Hoc Networks\", Duke University Technical Report CS-2000-06, 2000.",
          "ns-3 network simulator documentation, https://www.nsnam.org"]:
    N(x)
d.save("docs/RescueNet_Report.docx")
print("saved")
