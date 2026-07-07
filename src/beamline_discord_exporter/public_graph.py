"""Build the public-safe anonymous interaction graph from a private export.

This is the missing, reproducible step that was previously an inline
heredoc. It aggregates the private ``data/derived/direct_edges.jsonl``
(replies, mentions, reactions only -- co-presence excluded), maps Discord
user IDs to stable anonymous labels (``user_001`` ... by descending
weighted degree), and emits:

  - ``data/public/interaction_edges_weighted_anonymous.csv``
  - ``docs/interaction_graph_public_data.json``
  - ``docs/interaction_graph_public.html``

Node message counts come from the private raw message export
(``data/raw/messages/*.jsonl``), counted per ``author_id``. This is the
only place raw content is touched, and no message text, IDs, or names
survive into the public artifacts.

Run via the CLI:

    beamline-discord build-public-graph --private-root <export> --out .
"""

from __future__ import annotations

import csv
import json
import math
import random
from datetime import datetime, timezone
from pathlib import Path

DIRECT_EDGE_TYPES = {"reply", "mention", "reaction"}
TOP_N = 80
LAYOUT_SEED = 17
VIEW_W = 1400
VIEW_H = 950


def _read_direct_edges(direct_edges_path: Path):
    """Yield (source_user_id, target_user_id, edge_type) from the derived edges."""
    with direct_edges_path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            e = json.loads(line)
            if e.get("edge_type") not in DIRECT_EDGE_TYPES:
                continue
            yield e["source_user_id"], e["target_user_id"], e["edge_type"]


def _count_messages(messages_dir: Path) -> dict[str, int]:
    """Count raw exported message rows per author_id."""
    counts: dict[str, int] = {}
    if not messages_dir.exists():
        return counts
    for path in sorted(messages_dir.glob("*.jsonl")):
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                aid = rec.get("author_id")
                if aid:
                    counts[aid] = counts.get(aid, 0) + 1
    return counts


def _aggregate(pairs, messages):
    """Aggregate directional edge rows into undirected weighted pairs."""
    agg: dict[frozenset, dict] = {}
    for (a, b, etype) in pairs:
        key = frozenset((a, b))
        slot = agg.get(key)
        if slot is None:
            slot = {
                "a": a,
                "b": b,
                "interactions": 0.0,
                "reply": 0.0,
                "mention": 0.0,
                "reaction": 0.0,
                "a_to_b": 0.0,
                "b_to_a": 0.0,
            }
            agg[key] = slot
        slot["interactions"] += 1.0
        if etype == "reply":
            slot["reply"] += 1.0
        elif etype == "mention":
            slot["mention"] += 1.0
        elif etype == "reaction":
            slot["reaction"] += 1.0
        # directional orientation: keep a->b canonical but track both directions
        if a == slot["a"]:
            slot["a_to_b"] += 1.0
        else:
            slot["b_to_a"] += 1.0
    # assign stable unordered pair ordering for a_to_b/b_to_a regardless of key
    rows = []
    for slot in agg.values():
        u, v = sorted((slot["a"], slot["b"]))
        a_to_b = slot["a_to_b"] if slot["a"] == u else slot["b_to_a"]
        b_to_a = slot["b_to_a"] if slot["a"] == u else slot["a_to_b"]
        rows.append(
            {
                "u": u,
                "v": v,
                "interactions": slot["interactions"],
                "reply": slot["reply"],
                "mention": slot["mention"],
                "reaction": slot["reaction"],
                "a_to_b": a_to_b,
                "b_to_a": b_to_a,
            }
        )
    return rows


def _anon_map(users, pair_degree):
    """Map user IDs -> user_NNN by descending weighted degree, then ID string."""
    ordered = sorted(users, key=lambda u: (-pair_degree.get(u, 0.0), u))
    return {u: f"user_{i+1:03d}" for i, u in enumerate(ordered)}


def _layout(nodes, edges, seed=LAYOUT_SEED):
    """Deterministic force-directed layout in normalized space, then scale."""
    rng = random.Random(seed)
    n = len(nodes)
    if n == 0:
        return {}
    # initialize on a jittered circle
    pos = {}
    cx, cy = 0.5, 0.5
    radius = 0.42
    for i, uid in enumerate(nodes):
        ang = 2 * math.pi * i / max(n, 1)
        jx = (rng.random() - 0.5) * 0.05
        jy = (rng.random() - 0.5) * 0.05
        pos[uid] = [cx + radius * math.cos(ang) + jx, cy + radius * math.sin(ang) + jy]
    k = 0.9 / math.sqrt(n)
    iterations = 250
    for _ in range(iterations):
        disp = {uid: [0.0, 0.0] for uid in nodes}
        # repulsion
        for i in range(n):
            ui = nodes[i]
            xi, yi = pos[ui]
            for j in range(i + 1, n):
                uj = nodes[j]
                xj, yj = pos[uj]
                dx, dy = xi - xj, yi - yj
                d2 = dx * dx + dy * dy
                if d2 < 1e-6:
                    dx, dy = rng.random() - 0.5, rng.random() - 0.5
                    d2 = dx * dx + dy * dy + 1e-6
                d = math.sqrt(d2)
                f = (k * k) / d
                fx, fy = f * dx / d, f * dy / d
                disp[ui][0] += fx
                disp[ui][1] += fy
                disp[uj][0] -= fx
                disp[uj][1] -= fy
        # attraction along edges
        for e in edges:
            ui, uj = e["u"], e["v"]
            xi, yi = pos[ui]
            xj, yj = pos[uj]
            dx, dy = xi - xj, yi - yj
            d = math.hypot(dx, dy) or 1e-6
            f = (d * d) / k
            fx, fy = f * dx / d, f * dy / d
            disp[ui][0] -= fx
            disp[ui][1] -= fy
            disp[uj][0] += fx
            disp[uj][1] += fy
        # limit step and apply
        step_cap = 0.05
        for uid in nodes:
            dx, dy = disp[uid]
            dl = math.hypot(dx, dy) or 1e-6
            if dl > step_cap:
                dx, dy = dx / dl * step_cap, dy / dl * step_cap
            pos[uid][0] += dx
            pos[uid][1] += dy
    # normalize to viewBox
    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    spanx = maxx - minx or 1.0
    spany = maxy - miny or 1.0
    pad = 60
    scaled = {}
    for uid, (x, y) in pos.items():
        sx = pad + (x - minx) / spanx * (VIEW_W - 2 * pad)
        sy = pad + (y - miny) / spany * (VIEW_H - 2 * pad)
        scaled[uid] = [round(sx, 2), round(sy, 2)]
    return scaled


HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>ORI Discord direct interaction graph (anonymous public-safe)</title>
<style>
  body {{ margin:0; background:#080b10; color:#d8dde6; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }}
  header {{ padding:18px 22px; border-bottom:1px solid #1f2937; background:#0d1117; }}
  h1 {{ margin:0 0 8px; font-size:20px; }}
  .meta {{ color:#9aa7b6; font-size:13px; line-height:1.45; max-width:1100px; }}
  #wrap {{ display:grid; grid-template-columns: 1fr 330px; height: calc(100vh - 104px); }}
  svg {{ width:100%; height:100%; background: radial-gradient(circle at center, #111827 0, #080b10 70%); }}
  aside {{ border-left:1px solid #1f2937; padding:16px; overflow:auto; background:#0b0f16; }}
  .card {{ border:1px solid #243244; background:#111827; padding:12px; border-radius:10px; margin-bottom:12px; }}
  label {{ display:block; color:#9aa7b6; font-size:12px; margin-bottom:5px; }}
  input {{ width:100%; }}
  .node text {{ paint-order: stroke; stroke:#080b10; stroke-width:4px; fill:#e5e7eb; font-size:11px; pointer-events:none; }}
  .node circle {{ stroke:#d8b4fe; stroke-width:1.2; fill:#7c3aed; fill-opacity:.88; }}
  .edge {{ stroke:#60a5fa; stroke-opacity:.32; }}
  .edge.strong {{ stroke:#fbbf24; stroke-opacity:.6; }}
  .muted {{ color:#6b7280; }}
  table {{ width:100%; border-collapse:collapse; font-size:12px; }}
  td {{ border-bottom:1px solid #1f2937; padding:5px 2px; }}
</style>
</head>
<body>
<header>
  <h1>ORI Discord direct interaction graph (anonymous public-safe)</h1>
  <div class="meta">Edges aggregate direct reply, mention, and reaction interactions. Edge width is proportional to log(number of interactions). Co-presence edges are excluded because they are weaker evidence.<br/>Boundary: public-safe anonymous labels; no Discord IDs or message content. Generated {generated_at}.</div>
</header>
<div id="wrap">
  <svg id="graph" viewBox="0 0 {vw} {vh}" role="img"></svg>
  <aside>
    <div class="card">
      <label>Minimum interactions: <span id="minLabel">1</span></label>
      <input id="threshold" type="range" min="1" max="100" value="1" />
      <p class="muted">Drag right to reveal only stronger ties. The densest hairball becomes slightly less tragic.</p>
    </div>
    <div class="card" id="stats"></div>
    <div class="card"><b>Top ties</b><table id="topEdges"></table></div>
    <div class="card" id="detail">Hover a node or edge.</div>
  </aside>
</div>
<script id="semantic-map-data" type="application/json">{data_json}</script>
<script>
const data = JSON.parse(document.getElementById('semantic-map-data').textContent);
const svg = document.getElementById('graph');
const threshold = document.getElementById('threshold');
const minLabel = document.getElementById('minLabel');
const detail = document.getElementById('detail');
const stats = document.getElementById('stats');
const topEdges = document.getElementById('topEdges');
const nodeById = new Map(data.nodes.map(n => [n.id, n]));
const maxW = Math.max(...data.edges.map(e => e.weight), 1);
const maxD = Math.max(...data.nodes.map(n => n.degree), 1);
function width(w) {{ return 0.7 + 8 * Math.log1p(w) / Math.log1p(maxW); }}
function radius(d) {{ return 4 + 18 * Math.sqrt(d / maxD); }}
function visibleEdges() {{ return data.edges.filter(e => e.weight >= Number(threshold.value)); }}
function render() {{
  const edges = visibleEdges();
  const active = new Set(); edges.forEach(e => {{ active.add(e.source); active.add(e.target); }});
  minLabel.textContent = threshold.value;
  svg.innerHTML = '';
  const edgeLayer = document.createElementNS('http://www.w3.org/2000/svg','g');
  const nodeLayer = document.createElementNS('http://www.w3.org/2000/svg','g');
  svg.appendChild(edgeLayer); svg.appendChild(nodeLayer);
  for (const e of edges) {{
    const a=nodeById.get(e.source), b=nodeById.get(e.target);
    if (!a || !b) continue;
    const line=document.createElementNS('http://www.w3.org/2000/svg','line');
    line.setAttribute('x1',a.x); line.setAttribute('y1',a.y); line.setAttribute('x2',b.x); line.setAttribute('y2',b.y);
    line.setAttribute('class','edge' + (e.weight > maxW*.25 ? ' strong' : ''));
    line.setAttribute('stroke-width', width(e.weight));
    line.addEventListener('mouseenter', () => detail.innerHTML = `<b>${{a.label}} ↔ ${{b.label}}</b><br/>Interactions: ${{e.weight}}<br/>Replies: ${{e.reply}}<br/>Mentions: ${{e.mention}}<br/>Reactions: ${{e.reaction}}`);
    edgeLayer.appendChild(line);
  }}
  for (const n of data.nodes) {{
    if (!active.has(n.id) && edges.length) continue;
    const g=document.createElementNS('http://www.w3.org/2000/svg','g'); g.setAttribute('class','node');
    const c=document.createElementNS('http://www.w3.org/2000/svg','circle'); c.setAttribute('cx',n.x); c.setAttribute('cy',n.y); c.setAttribute('r',radius(n.degree));
    const t=document.createElementNS('http://www.w3.org/2000/svg','text'); t.setAttribute('x',n.x+radius(n.degree)+4); t.setAttribute('y',n.y+4); t.textContent=n.label.length>24?n.label.slice(0,22)+'…':n.label;
    g.appendChild(c); g.appendChild(t);
    g.addEventListener('mouseenter', () => detail.innerHTML = `<b>${{n.label}}</b><br/>Weighted direct degree: ${{n.degree}}<br/>Exported messages: ${{n.messages}}`);
    nodeLayer.appendChild(g);
  }}
  stats.innerHTML = `<b>Visible graph</b><br/>Nodes: ${{active.size || data.nodes.length}} / ${{data.visible_node_count}}<br/>Edges: ${{edges.length}}<br/>Direct pairs in export: ${{data.total_direct_pairs}}<br/>Direct interactions in export: ${{data.total_direct_interactions}}`;
  const top = edges.slice().sort((a,b)=>b.weight-a.weight).slice(0,15);
  topEdges.innerHTML = top.map(e => {{ const a=nodeById.get(e.source), b=nodeById.get(e.target); return `<tr><td>${{a.label}} ↔ ${{b.label}}</td><td style="text-align:right">${{e.weight}}</td></tr>`; }}).join('');
}}
threshold.addEventListener('input', render);
render();
</script>
</body>
</html>
"""


def build_public_graph(
    private_root: Path,
    out_root: Path,
    *,
    top_n: int = TOP_N,
    seed: int = LAYOUT_SEED,
) -> dict:
    private_root = Path(private_root)
    out_root = Path(out_root)
    direct_edges_path = private_root / "data" / "derived" / "direct_edges.jsonl"
    messages_dir = private_root / "data" / "raw" / "messages"

    if not direct_edges_path.exists():
        raise FileNotFoundError(f"no derived direct edges at {direct_edges_path}")

    pairs = list(_read_direct_edges(direct_edges_path))
    messages = _count_messages(messages_dir)
    rows = _aggregate(pairs, messages)

    # degree per user (whole export, for anon ordering + totals)
    pair_degree: dict[str, float] = {}
    for r in rows:
        pair_degree[r["u"]] = pair_degree.get(r["u"], 0.0) + r["interactions"]
        pair_degree[r["v"]] = pair_degree.get(r["v"], 0.0) + r["interactions"]

    users = set(pair_degree)
    anon = _anon_map(users, pair_degree)

    # top-N by weighted degree
    top_users = sorted(users, key=lambda u: (-pair_degree[u], u))[:top_n]
    top_set = set(top_users)

    # edges among top-N
    visible_rows = [r for r in rows if r["u"] in top_set and r["v"] in top_set]
    visible_rows.sort(key=lambda r: -r["interactions"])

    positions = _layout(top_users, visible_rows, seed=seed)

    nodes = []
    for uid in top_users:
        nodes.append(
            {
                "id": anon[uid],
                "label": anon[uid],
                "x": positions[uid][0],
                "y": positions[uid][1],
                "degree": round(pair_degree[uid], 2),
                "messages": messages.get(uid, 0),
            }
        )

    edges_out = []
    for r in visible_rows:
        edges_out.append(
            {
                "source": anon[r["u"]],
                "target": anon[r["v"]],
                "weight": round(r["interactions"], 2),
                "reply": round(r["reply"], 2),
                "mention": round(r["mention"], 2),
                "reaction": round(r["reaction"], 2),
            }
        )

    generated_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "title": "ORI Discord direct interaction graph (anonymous public-safe)",
        "privacy": "public-safe anonymous labels; no Discord IDs or message content",
        "generated_at": generated_at,
        "visible_node_count": len(nodes),
        "total_direct_pairs": len(rows),
        "total_direct_interactions": round(sum(r["interactions"] for r in rows), 2),
        "note": "Edges aggregate direct reply, mention, and reaction interactions. Edge width is proportional to log(number of interactions). Co-presence edges are excluded because they are weaker evidence.",
        "nodes": nodes,
        "edges": edges_out,
    }

    # write public CSV
    public_csv = out_root / "data" / "public" / "interaction_edges_weighted_anonymous.csv"
    public_csv.parent.mkdir(parents=True, exist_ok=True)
    with public_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            ["user_a", "user_b", "interactions", "reply", "mention", "reaction", "a_to_b", "b_to_a"]
        )
        for r in visible_rows:
            w.writerow(
                [
                    anon[r["u"]],
                    anon[r["v"]],
                    r["interactions"],
                    r["reply"],
                    r["mention"],
                    r["reaction"],
                    r["a_to_b"],
                    r["b_to_a"],
                ]
            )

    # write data json
    data_json_path = out_root / "docs" / "interaction_graph_public_data.json"
    data_json_path.parent.mkdir(parents=True, exist_ok=True)
    data_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # write html
    html = HTML_TEMPLATE.format(
        generated_at=generated_at,
        data_json=json.dumps(payload, indent=2),
        vw=VIEW_W,
        vh=VIEW_H,
    )
    html_path = out_root / "docs" / "interaction_graph_public.html"
    html_path.write_text(html, encoding="utf-8")

    return {
        "distinct_users": len(users),
        "total_direct_pairs": len(rows),
        "total_direct_interactions": payload["total_direct_interactions"],
        "visible_nodes": len(nodes),
        "visible_edges": len(edges_out),
        "html": str(html_path),
        "data_json": str(data_json_path),
        "csv": str(public_csv),
    }
