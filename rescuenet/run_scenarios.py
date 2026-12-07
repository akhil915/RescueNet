"""
RescueNet 2.0 - Extended Scenario Evaluation and Benchmarking Suite.

Executes scenarios S1 through S8 across 5 random seeds:
  * S1: Normal Network (Flooding baseline vs AODV-style)
  * S2: Node Failure & Route Recovery (Flooding vs AODV)
  * S3: Network Congestion & Priority Scheduling (FIFO vs Priority Scheduling)
  * S4: Mobile Nodes (Flooding vs AODV)
  * S5: Network Partition & Store-Carry-Forward (AODV without SCF vs Store-Carry-Forward)
  * S6: Energy-Aware Routing & Network Lifetime (Standard AODV vs Energy-Aware Routing)
  * S7: Adaptive Routing under Dynamic Conditions (Static AODV vs Adaptive Controller)
  * S8: Reliable Message Delivery & ACK Retransmission (Unreliable vs Reliable Delivery)

Generates:
  * results/results.csv
  * results/results.md
  * results/flood_vs_aodv.png
  * results/priority_congestion.png
  * results/scf_partition_delivery.png
  * results/energy_lifetime_comparison.png
  * results/adaptive_comparison.png
"""
import csv
import os
import sys

from simulator import Network

OUT = "results"
SEEDS = [1, 2, 3, 4, 5]


def run(cfg, ticks, events=None):
    """
    Simulates network over `ticks`.
    events: {tick: [(action, param), ...]}
    action can be 'kill', 'revive', 'partition', 'reconnect'.
    """
    net = Network(**cfg)
    events = events or {}
    for _ in range(ticks):
        current_step = net.tick + 1
        for item in events.get(current_step, []):
            action = item[0]
            if action in ("kill", "revive"):
                getattr(net, action)(item[1])
            elif action == "partition":
                net.partition_groups()
            elif action == "reconnect":
                net.reconnect_groups()
            elif action == "add_drone":
                net.add_drone()
        net.step()
    return net


def failure_events(cfg, seed):
    # Fail 20% of nodes at t=100, revive half at t=200
    probe = Network(**cfg)
    endpoints = {n for f in probe.flows for n in f}
    pool = [i for i in probe.nodes if i not in endpoints]
    probe.rng.shuffle(pool)
    k = max(1, int(0.2 * cfg["n"]))
    victims = pool[:k]
    return {
        100: [("kill", v) for v in victims],
        200: [("revive", v) for v in victims[: k // 2]],
    }


def partition_reconnect_events():
    # Partition network at t=60, restore connectivity at t=160
    return {
        60: [("partition", None)],
        160: [("reconnect", None)],
    }


def average(rows, keys):
    res = {}
    for k in keys:
        vals = [r.get(k, 0.0) for r in rows]
        # Handle string or numeric
        numeric_vals = [v for v in vals if isinstance(v, (int, float))]
        if numeric_vals:
            res[k] = round(sum(numeric_vals) / len(numeric_vals), 2)
        else:
            res[k] = rows[0].get(k, "")
    return res


KEYS = [
    "pdr", "pdr_SOS", "pdr_MEDICAL", "pdr_INFO", "avg_delay", "delay_SOS",
    "avg_hops", "overhead", "tx_ctrl", "route_breaks", "avg_recovery",
    "avg_battery", "min_battery", "depleted_nodes", "network_lifetime",
    "scf_delivered", "pdr_reliable", "duplicates_suppressed", "retransmissions"
]


def main():
    os.makedirs(OUT, exist_ok=True)
    scenarios = []

    # -------------------------------------------------------------
    # S1 - Normal network: baseline flooding vs AODV-style routing
    for proto in ("flood", "aodv"):
        scenarios.append((
            "S1 Normal network", proto, True,
            dict(n=30, protocol=proto, priority=True, traffic_rate=1.0, energy_aware=False),
            300, None
        ))

    # S2 - Node failures and recovery
    for proto in ("flood", "aodv"):
        scenarios.append((
            "S2 Node failure + recovery", proto, True,
            dict(n=30, protocol=proto, priority=True, traffic_rate=1.0, energy_aware=False),
            300, "failure"
        ))

    # S3 - Congestion: priority scheduling off vs on (AODV)
    for pri in (False, True):
        scenarios.append((
            "S3 Congestion", "aodv", pri,
            dict(n=30, protocol="aodv", priority=pri, traffic_rate=8.0, capacity=1, queue_limit=10, energy_aware=False),
            300, None
        ))

    # S4 - Mobile nodes
    for proto in ("flood", "aodv"):
        scenarios.append((
            "S4 Mobile nodes", proto, True,
            dict(n=30, protocol=proto, priority=True, traffic_rate=1.0, mobility=1.5, energy_aware=False),
            300, None
        ))

    # -------------------------------------------------------------
    # S5 - Store-Carry-Forward during network partition (Disconnect t=60, Reconnect t=160)
    # Compare AODV without SCF fallback vs Store-Carry-Forward (SCF)
    scenarios.append((
        "S5 Network partition (No SCF)", "aodv", True,
        dict(n=30, protocol="aodv", priority=True, traffic_rate=1.0, enable_scf_fallback=False),
        260, "partition"
    ))
    scenarios.append((
        "S5 Network partition (SCF DTN)", "scf", True,
        dict(n=30, protocol="scf", priority=True, traffic_rate=1.0, enable_scf_fallback=True),
        260, "partition"
    ))

    # S6 - Energy-aware routing: standard vs energy-aware routing
    for ea in (False, True):
        scenarios.append((
            f"S6 Energy-Aware ({'Active' if ea else 'Disabled'})", "aodv", True,
            dict(n=30, protocol="aodv", priority=True, traffic_rate=3.0, capacity=2, energy_aware=ea),
            320, None
        ))

    # S7 - Adaptive routing under dynamic topology churn
    for proto in ("aodv", "auto"):
        scenarios.append((
            f"S7 Dynamic Churn ({proto.upper()})", proto, True,
            dict(n=30, protocol=proto, priority=True, traffic_rate=1.5, mobility=1.8),
            250, "partition"
        ))

    # S8 - Reliable message delivery (ACKs & retransmissions)
    for rel_ack in (False, True):
        scenarios.append((
            f"S8 Reliable Delivery ({'ACK On' if rel_ack else 'No Retry'})", "aodv", True,
            dict(n=30, protocol="aodv", priority=True, traffic_rate=2.0, max_retries=3 if rel_ack else 0),
            250, "failure"
        ))

    # S9 - Permanent Partition: SCF alone vs SCF + Autonomous Rescue Drone Mule
    for use_drone in (False, True):
        scenarios.append((
            f"S9 Drone Mule Partition ({'With Drone' if use_drone else 'No Drone'})", "scf", True,
            dict(n=26, protocol="scf", priority=True, traffic_rate=1.0),
            260, "drone_partition" if use_drone else "perm_partition"
        ))

    table = []
    print("================================================================================")
    print("RescueNet 2.0 - Running Experimental Evaluation Scenarios (5 seeds per test)")
    print("================================================================================")

    for name, proto, pri, cfg, ticks, ev_type in scenarios:
        rows = []
        for s in SEEDS:
            c = dict(cfg, seed=s)
            ev = None
            if ev_type == "failure":
                ev = failure_events(c, s)
            elif ev_type == "partition":
                ev = partition_reconnect_events()
            elif ev_type == "perm_partition":
                ev = {1: [("partition", None)]}
            elif ev_type == "drone_partition":
                ev = {1: [("partition", None), ("add_drone", None)]}

            net_inst = run(c, ticks, ev)
            rows.append(net_inst.summary())

        avg = average(rows, KEYS)
        avg.update(scenario=name, protocol=proto, priority="on" if pri else "off")
        table.append(avg)
        print(f"[{name}] {proto:5s} | PDR: {avg['pdr']:5.1f}% | SOS: {avg['pdr_SOS']:5.1f}% | Overhead: {avg['overhead']:5.2f} | Lifetime: {avg['network_lifetime']}")

    cols = ["scenario", "protocol", "priority"] + KEYS
    csv_path = f"{OUT}/results.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(table)

    md_path = f"{OUT}/results.md"
    with open(md_path, "w") as f:
        f.write("# RescueNet 2.0 - Comprehensive Scenario Benchmark Results\n\n")
        f.write("| " + " | ".join(cols) + " |\n|" + "---|" * len(cols) + "\n")
        for r in table:
            f.write("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |\n")

    print(f"\nSaved benchmark outputs to {csv_path} and {md_path}")

    try:
        charts(table)
        print("Generated all comparison charts in results/*.png")
    except Exception as e:
        print("Chart generation skipped or error:", e)


def charts(table):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def pick(sc_substr, proto=None, pri=None):
        for r in table:
            if sc_substr in r["scenario"]:
                if proto is not None and r["protocol"] != proto:
                    continue
                if pri is not None and r["priority"] != pri:
                    continue
                return r
        return {}

    # Chart 1: PDR and overhead, flooding vs AODV (Preserved from baseline)
    names = ["S1 Normal network", "S2 Node failure + recovery", "S4 Mobile nodes"]
    fig, ax = plt.subplots(1, 2, figsize=(10.5, 4.0))
    x = range(len(names))
    for off, proto, col in ((-0.2, "flood", "#c0504d"), (0.2, "aodv", "#4f81bd")):
        pdr_vals = [pick(n, proto=proto).get("pdr", 0) for n in names]
        ovh_vals = [pick(n, proto=proto).get("overhead", 0) for n in names]
        ax[0].bar([i + off for i in x], pdr_vals, 0.38, label=proto, color=col)
        ax[1].bar([i + off for i in x], ovh_vals, 0.38, label=proto, color=col)

    for a, t, ylab in zip(ax, ("Packet Delivery Ratio (PDR)", "Transmissions per Delivered Packet"),
                           ("PDR (%)", "Overhead (tx/delivery)")):
        a.set_xticks(list(x))
        a.set_xticklabels(["Normal", "Failures", "Mobile"])
        a.set_title(t, fontsize=11, fontweight="bold")
        a.set_ylabel(ylab)
        a.legend(loc="upper right", frameon=True)
        a.grid(True, linestyle=":", alpha=0.5)
    plt.tight_layout()
    plt.savefig(f"{OUT}/flood_vs_aodv.png", dpi=160)
    plt.close()

    # Chart 2: Congestion, priority off vs on (Preserved from baseline)
    off = pick("S3 Congestion", pri="off")
    on = pick("S3 Congestion", pri="on")
    fig, ax = plt.subplots(figsize=(6.5, 4.0))
    labels = ["SOS", "MEDICAL", "INFO"]
    xs = range(3)
    ax.bar([i - 0.2 for i in xs], [off.get(f"pdr_{k}", 0) for k in labels], 0.38, label="FIFO (No Priority)", color="#c0504d")
    ax.bar([i + 0.2 for i in xs], [on.get(f"pdr_{k}", 0) for k in labels], 0.38, label="RescueNet Priority Queue", color="#2ecc71")
    ax.set_xticks(list(xs))
    ax.set_xticklabels(labels, fontweight="bold")
    ax.set_ylabel("Delivery Ratio (%)")
    ax.set_title("S3: Congestion - Delivery Ratio by Emergency Category", fontsize=11, fontweight="bold")
    ax.legend(frameon=True)
    ax.grid(True, linestyle=":", alpha=0.5)
    plt.tight_layout()
    plt.savefig(f"{OUT}/priority_congestion.png", dpi=160)
    plt.close()

    # Chart 3: Store-Carry-Forward (SCF) partition delivery
    no_scf = pick("S5 Network partition (No SCF)")
    with_scf = pick("S5 Network partition (SCF DTN)")
    fig, ax = plt.subplots(1, 2, figsize=(10.0, 4.0))
    x_scf = [0, 1]
    ax[0].bar([0], [no_scf.get("pdr", 0)], 0.45, label="AODV (No SCF)", color="#e74c3c")
    ax[0].bar([1], [with_scf.get("pdr", 0)], 0.45, label="Store-Carry-Forward", color="#2ecc71")
    ax[0].set_xticks([0, 1])
    ax[0].set_xticklabels(["Standard AODV\n(Drops on Partition)", "Store-Carry-Forward\n(Delivered Post-Reconnection)"])
    ax[0].set_ylabel("Packet Delivery Ratio (%)")
    ax[0].set_title("Partition Resilience: PDR Comparison", fontweight="bold")
    ax[0].grid(True, linestyle=":", alpha=0.5)

    ax[1].bar([0], [no_scf.get("pdr_SOS", 0)], 0.45, label="Standard AODV", color="#e74c3c")
    ax[1].bar([1], [with_scf.get("pdr_SOS", 0)], 0.45, label="Store-Carry-Forward", color="#2ecc71")
    ax[1].set_xticks([0, 1])
    ax[1].set_xticklabels(["Standard AODV", "Store-Carry-Forward"])
    ax[1].set_ylabel("SOS Delivery Ratio (%)")
    ax[1].set_title("Life-Critical SOS Delivery During Partition", fontweight="bold")
    ax[1].grid(True, linestyle=":", alpha=0.5)
    plt.tight_layout()
    plt.savefig(f"{OUT}/scf_partition_delivery.png", dpi=160)
    plt.close()

    # Chart 4: Energy-Aware Routing Lifetime & Residual Battery
    ea_off = pick("S6 Energy-Aware (Disabled)")
    ea_on = pick("S6 Energy-Aware (Active)")
    fig, ax = plt.subplots(1, 2, figsize=(10.0, 4.0))
    ax[0].bar([0], [ea_off.get("network_lifetime", 0)], 0.45, label="Standard Routing", color="#e67e22")
    ax[0].bar([1], [ea_on.get("network_lifetime", 0)], 0.45, label="Energy-Aware Routing", color="#3498db")
    ax[0].set_xticks([0, 1])
    ax[0].set_xticklabels(["Standard Routing", "Energy-Aware Routing"])
    ax[0].set_ylabel("Network Lifetime (Ticks until 1st Depletion)")
    ax[0].set_title("Network Lifetime Comparison", fontweight="bold")
    ax[0].grid(True, linestyle=":", alpha=0.5)

    ax[1].bar([0], [ea_off.get("min_battery", 0)], 0.45, label="Standard Routing", color="#e67e22")
    ax[1].bar([1], [ea_on.get("min_battery", 0)], 0.45, label="Energy-Aware Routing", color="#3498db")
    ax[1].set_xticks([0, 1])
    ax[1].set_xticklabels(["Standard Routing", "Energy-Aware Routing"])
    ax[1].set_ylabel("Minimum Node Battery Residual (%)")
    ax[1].set_title("Worst-Case Node Depletion Prevention", fontweight="bold")
    ax[1].grid(True, linestyle=":", alpha=0.5)
    plt.tight_layout()
    plt.savefig(f"{OUT}/energy_lifetime_comparison.png", dpi=160)
    plt.close()

    # Chart 5: Adaptive Controller Performance under Dynamic Churn
    ad_aodv = pick("S7 Dynamic Churn (AODV)")
    ad_auto = pick("S7 Dynamic Churn (AUTO)")
    fig, ax = plt.subplots(figsize=(6.5, 4.0))
    ax.bar([0], [ad_aodv.get("pdr", 0)], 0.4, label="Static AODV", color="#95a5a6")
    ax.bar([1], [ad_auto.get("pdr", 0)], 0.4, label="Adaptive Controller (RescueNet 2.0)", color="#9b59b6")
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["Static AODV", "RescueNet 2.0 Adaptive Controller"])
    ax.set_ylabel("Overall Delivery Ratio (%)")
    ax.set_title("S7: Dynamic Topology Churn & Partition Resilience", fontsize=11, fontweight="bold")
    ax.legend(frameon=True)
    ax.grid(True, linestyle=":", alpha=0.5)
    plt.tight_layout()
    plt.savefig(f"{OUT}/adaptive_comparison.png", dpi=160)
    plt.close()

    # Chart 6: Autonomous Rescue Drone (DTN Data Mule) under Permanent Partition
    dr_off = pick("S9 Drone Mule Partition (No Drone)")
    dr_on = pick("S9 Drone Mule Partition (With Drone)")
    if dr_off and dr_on:
        fig, ax = plt.subplots(1, 2, figsize=(10.0, 4.0))
        ax[0].bar([0], [dr_off.get("pdr", 0)], 0.45, color="#e74c3c")
        ax[0].bar([1], [dr_on.get("pdr", 0)], 0.45, color="#00bcd4")
        ax[0].set_xticks([0, 1])
        ax[0].set_xticklabels(["SCF Alone\n(Permanent Partition)", "SCF + Rescue Drone\n(Autonomous Data Mule)"])
        ax[0].set_ylabel("Overall Delivery Ratio (%)")
        ax[0].set_title("S9: Permanent Partition Delivery", fontweight="bold")
        ax[0].grid(True, linestyle=":", alpha=0.5)

        ax[1].bar([0], [dr_off.get("pdr_SOS", 0)], 0.45, color="#e74c3c")
        ax[1].bar([1], [dr_on.get("pdr_SOS", 0)], 0.45, color="#00bcd4")
        ax[1].set_xticks([0, 1])
        ax[1].set_xticklabels(["SCF Alone", "SCF + Rescue Drone"])
        ax[1].set_ylabel("SOS Delivery Ratio (%)")
        ax[1].set_title("S9: Cross-Partition SOS Ferrying", fontweight="bold")
        ax[1].grid(True, linestyle=":", alpha=0.5)
        plt.tight_layout()
        plt.savefig(f"{OUT}/drone_mule_partition.png", dpi=160)
        plt.close()


if __name__ == "__main__":
    main()
