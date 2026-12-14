"""Write a self-contained HTML explorer for a graph JSON export."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
VIS_NETWORK = ROOT / "assets" / "vis-network.min.js"


def render(graph_path, html_path):
    graph = json.loads(graph_path.read_bytes())
    nodes = [{"id": n["id"], "type": n["type"], "label": n["properties"].get("title", n["properties"].get("name")),
              **{k: n["properties"][k] for k in ("year", "scope", "source_url") if k in n["properties"]}}
             for n in graph["nodes"]]
    grouped = {}
    for edge in graph["edges"]:
        key = edge["source"], edge["type"], edge["target"]
        row = grouped.setdefault(key, {"source": key[0], "type": key[1], "target": key[2], "evidence": []})
        row["evidence"].append({k: edge[k] for k in ("provenance", "work_id", "passage_id", "quote",
                                                    "confidence", "status", "extraction_method") if k in edge})
    payload = json.dumps({"nodes": nodes, "edges": list(grouped.values())}, ensure_ascii=False,
                         separators=(",", ":")).replace("<", "\\u003c")
    template = (ROOT / "graph_template.html").read_text(encoding="utf-8")
    library = VIS_NETWORK.read_text(encoding="utf-8")
    html_path.parent.mkdir(parents=True, exist_ok=True)
    page = template.replace("/* VIS_NETWORK */", library, 1)
    html_path.write_text(page.replace("/* GRAPH_DATA */", payload, 1), encoding="utf-8")
    print(f"{len(nodes)} nodes, {len(grouped)} directed links")

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--graph", type=Path, default=OUTPUT / "graph.json")
parser.add_argument("--html", type=Path, default=OUTPUT / "knowledge_graph_interactive.html")
args = parser.parse_args()
render(args.graph, args.html)
