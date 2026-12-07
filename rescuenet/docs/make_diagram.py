"""
Generates the comprehensive architecture diagram for RescueNet 2.0.
"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

fig, ax = plt.subplots(figsize=(12, 7.5))
ax.set_xlim(0, 120)
ax.set_ylim(0, 80)
ax.axis("off")


def box(x, y, w, h, title, lines=(), fc="#e8f1fb", ec="#2b5c8a", lw=1.6):
    ax.add_patch(
        FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=fc, ec=ec, lw=lw)
    )
    ax.text(x + w / 2, y + h - 2.2, title, ha="center", va="top", fontsize=9.5, weight="bold", color="#14283d")
    for i, l in enumerate(lines):
        ax.text(x + w / 2, y + h - 5.5 - i * 2.3, l, ha="center", va="top", fontsize=7.8, color="#26384a")


def arrow(x1, y1, x2, y2, label="", dy=1.2):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="-|>", lw=1.5, color="#44566b"))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + dy, label, ha="center", fontsize=7.5, color="#44566b", style="italic")


# Title
ax.text(60, 78.5, "RescueNet 2.0 - Modular System Architecture & Data Pipeline", ha="center", fontsize=13.5, weight="bold", color="#14283d")

# Row 1: Upper Pipeline (Inputs, Reliability, Scheduling, Energy)
box(2, 57, 26, 17, "1. Smart SOS & Sources", [
    "Traffic generator & Flows",
    "6 disaster alert categories",
    "Simulated GPS coordinates",
    "Highest priority SOS override"
], "#fdf1e3", "#b9722a")

box(32, 57, 26, 17, "2. Reliable Delivery", [
    "Unique Msg ID assignment",
    "End-to-end ACK tracking",
    "Timeout & retransmissions",
    "Duplicate check & TTL drop"
], "#f4ecfb", "#6d32a8")

box(62, 57, 26, 17, "3. Congestion & Scheduler", [
    "Per-node queue monitoring",
    "Starvation aging mechanism",
    "Priority queue (SOS top)",
    "Congestion level detection"
], "#e9f6ec", "#2f7d4a")

box(92, 57, 26, 17, "4. Energy Management", [
    "Battery tracking (0 - 100%)",
    "Tx/Rx/Fwd energy costs",
    "Low-battery penalty metric",
    "Depletion & recharge logic"
], "#e1f5fe", "#0288d1")

# Row 2: Core Routing & Partition Handling
box(2, 33, 36, 18, "5. Adaptive Routing Controller", [
    "Real-time condition sensing: connectivity,",
    "partition status, failure rate, mobility",
    "Dynamic selection: AODV / Flooding / SCF",
    "Transparent selection rationale logging"
], "#e8f1fb", "#2b5c8a")

box(42, 33, 36, 18, "6. Multi-Protocol Engine", [
    "AODV-style: RREQ / RREP / RERR, route table",
    "Baseline Flooding: multi-path broadcast",
    "Local route repair & break handling",
    "Energy-aware path cost evaluation"
], "#fff9c4", "#f57f17")

box(82, 33, 36, 18, "7. Store-Carry-Forward (DTN)", [
    "Per-node DTN message buffers",
    "Partitioned network storage",
    "Opportunistic encounter forwarding",
    "Reconnection bundle delivery"
], "#ffebee", "#c62828")

# Row 3: Physical Link Layer & Scenarios
box(2, 10, 56, 17, "8. Wireless Link Layer & Fault Simulator", [
    "Simulated disaster nodes (x, y), radio range propagation",
    "Dynamic links: distance <= radio range and both nodes active",
    "Node mobility (random walk) & node failure/revival injection",
    "Network group partitioning & reconnection controls"
], "#f3e5f5", "#7b1fa2")

box(62, 10, 56, 17, "9. Extended Scenario Runner (S1 - S8)", [
    "S1 normal  S2 failures  S3 congestion  S4 mobility",
    "S5 partition & SCF  S6 energy lifetime  S7 adaptive  S8 reliable",
    "5 random seeds -> CSV benchmark, markdown table & charts"
], "#ede7f6", "#4527a0")

# Row 4: Outputs & UI
box(2, 1, 56, 7, "10. Flask Dashboard & Geographical Rescue Map", [
    "Dual-view: Canvas & Leaflet OSM map, node inspection, emergency feed"
], "#e0f2f1", "#00796b")

box(62, 1, 56, 7, "11. Benchmark Artifacts & Documentation", [
    "results.csv / results.md / 5 PNG comparison charts, technical report"
], "#f5f5f5", "#424242")

# Flow Arrows
arrow(28, 65, 32, 65, "message")
arrow(58, 65, 62, 65, "reliable pkt")
arrow(88, 65, 92, 65, "cost metric")
arrow(20, 57, 20, 51, "")
arrow(50, 42, 20, 51, "strategy")
arrow(38, 42, 42, 42, "select")
arrow(78, 42, 82, 42, "unreachable")
arrow(20, 33, 20, 27, "phy links")
arrow(60, 33, 60, 27, "packet tx")
arrow(30, 10, 30, 8, "")
arrow(90, 10, 90, 8, "")

os.makedirs("docs", exist_ok=True)
plt.savefig("docs/architecture.png", dpi=180, bbox_inches="tight", facecolor="white")
plt.close()
print("Saved docs/architecture.png successfully!")
