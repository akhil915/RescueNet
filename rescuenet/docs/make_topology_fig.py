import sys
sys.path.insert(0, ".")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from simulator import Network

net = Network(n=30, protocol="aodv", priority=True, traffic_rate=1.0, seed=1)
def latest_path(net, flow, since=0):
    best = None
    for p in net.last_paths:
        if (p["path"][0], p["path"][-1]) == flow and p["tick"] > since:
            best = p
    return best

# warm up, then choose the flow whose delivered path is longest (>= 4 nodes)
for _ in range(150):
    net.step()
def reachable_without(net, src, dst, banned):
    seen, stack = {src}, [src]
    while stack:
        cur = stack.pop()
        for nb in net.neighbors(cur):
            if nb != banned and nb not in seen:
                seen.add(nb); stack.append(nb)
    return dst in seen

choice = None
for p in sorted(net.last_paths, key=lambda q: -len(q["path"])):
    if len(p["path"]) < 4:
        continue
    f = (p["path"][0], p["path"][-1])
    for v in p["path"][1:-1]:
        if reachable_without(net, f[0], f[1], v):   # an alternative path exists
            choice = (f, p, v)
            break
    if choice:
        break
assert choice, "no suitable flow; try another seed"
flow, before, victim = choice
snap_before = (net.state(), list(before["path"]))
t_kill = net.tick
net.kill(victim)
after = None
for _ in range(80):
    net.step()
    cand = latest_path(net, flow, since=t_kill)
    if cand and victim not in cand["path"]:
        after = cand
        break
snap_after = (net.state(), list(after["path"]) if after else [])

def draw(ax, snap, title, dead=None):
    st, path = snap
    pos = {n["id"]: (n["x"], n["y"]) for n in st["nodes"]}
    for a, b in st["links"]:
        ax.plot(*zip(pos[a], pos[b]), color="#c9d3dd", lw=0.8, zorder=1)
    if path:
        ax.plot(*zip(*[pos[i] for i in path]), color="#2b5c8a", lw=3, zorder=2)
    for n in st["nodes"]:
        c = "#3ddc97" if n["alive"] else "#667788"
        ax.scatter(*pos[n["id"]], s=230, color=c, edgecolor="#14283d", zorder=3)
        ax.text(*pos[n["id"]], str(n["id"]), ha="center", va="center", fontsize=7, zorder=4)
    if dead is not None:
        ax.scatter(*pos[dead], s=420, marker="X", color="#d9362b", zorder=5)
    ax.set_title(title, fontsize=10); ax.set_xticks([]); ax.set_yticks([]); ax.set_aspect("equal")

fig, ax = plt.subplots(1, 2, figsize=(10, 4.8))
draw(ax[0], snap_before, f"Before failure: flow {flow[0]} -> {flow[1]} via {'-'.join(map(str, snap_before[1]))}")
draw(ax[1], snap_after, f"After node {victim} fails (t={t_kill}): rerouted via {'-'.join(map(str, snap_after[1])) or 'no route yet'}", dead=victim)
plt.tight_layout()
plt.savefig("docs/topology_failure.png", dpi=150, facecolor="white")
print("flow", flow, "before", snap_before[1], "victim", victim, "after", snap_after[1],
      "recovered in", (after["tick"] - t_kill) if after else None, "ticks")
