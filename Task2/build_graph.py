"""Validate Qwen output and extend the Task 1 graph with reviewed text facts."""

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
TASK1 = ROOT.parent / "Task1"
RAW = DATA / "qwen"
KINDS = {"M": "Method", "T": "Technology", "P": "DataProblem"}
RELATIONS = {"U": ("USES", "Technology"), "A": ("ADDRESSES", "DataProblem")}
TARGET_TYPES = dict(RELATIONS.values())
TASK1_TYPES = {"AUTHORED_BY": ("Work", "Person"), "PUBLISHED_IN": ("Work", "Venue")}
GENERIC = {"data", "method", "approach", "framework", "system", "technology", "model",
           "our approach", "our method", "the method", "this method", "study", "research"}


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def usable_response(response):
    if response.get("done_reason") != "stop":
        return False
    try:
        result = json.loads(response["message"]["content"])
        return isinstance(result, dict) and set(result) == {"e", "r"} and all(
            isinstance(value, list) for value in result.values())
    except (ValueError, KeyError, TypeError):
        return False


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def spans(text, phrase):
    if not isinstance(phrase, str) or not phrase or phrase != phrase.strip():
        return []
    prefix = r"(?<!\w)" if phrase[0].isalnum() else ""
    suffix = r"(?!\w)" if phrase[-1].isalnum() else ""
    return [(match.start(), match.end()) for match in re.finditer(prefix + re.escape(phrase) + suffix, text)]


def mention_key(row):
    return row["passage_id"], row["type"], row["start"], row["end"]


def relation_key(row):
    return row["type"], mention_key(row["method"]), mention_key(row["target"])


def unique_id(prefix, key):
    return prefix + ":" + text_hash(json.dumps(key, ensure_ascii=False))[:24]


def mention(passage, kind, start, end):
    return {"passage_id": passage["id"], "type": kind, "start": start, "end": end,
            "surface": passage["text"][start:end]}


def bind_relation(passage, kind, method, target, quote):
    text = passage["text"]
    quotes = spans(text, quote)
    if len(quotes) != 1:
        raise ValueError("quote is absent or repeated in the passage")
    start, end = quotes[0]
    endpoints = []
    for phrase, entity_type in ((method, "Method"), (target, TARGET_TYPES[kind])):
        hits = [(a, b) for a, b in spans(text, phrase) if start <= a and b <= end]
        if len(hits) != 1 or normalize(phrase) in GENERIC:
            raise ValueError(f"endpoint is generic, absent or repeated inside the quote: {phrase}")
        endpoints.append(mention(passage, entity_type, *hits[0]))
    head, tail = endpoints
    if max(head["start"], tail["start"]) < min(head["end"], tail["end"]):
        raise ValueError("endpoints overlap")
    result = {"type": kind, "method": head, "target": tail, "quote": quote,
              "quote_start": start, "quote_end": end}
    return {"id": unique_id("candidate", (relation_key(result), start, end)), **result}


def validated_output(paper, settings):
    def load(path, retry=False):
        record = read_json(path)
        request = {
            "model": settings["model"], "think": settings["think"], "stream": False,
            "options": settings["retry_options" if retry else "options"], "format": settings["schema"],
            "messages": [
                {"role": "system", "content": settings["system_prompt"]},
                {"role": "user", "content": "\n".join(f"{p['number']}. {p['text']}" for p in paper["passages"])},
            ],
        }
        if record["request"] != request or record["request_hash"] != text_hash(json.dumps(request, sort_keys=True)):
            raise ValueError(f'Raw input differs from the frozen source for {paper["id"]}')
        return record["response"]

    response = load(RAW / f'{paper["id"]}.json')
    issues = []
    if not usable_response(response):
        retry_path = RAW / "retry" / f'{paper["id"]}.json'
        if retry_path.exists():
            retried = load(retry_path, retry=True)
            issues.append({"record": paper["id"], "reason": "first generation required a retry",
                           "done_reason": response.get("done_reason"), "retry_usable": usable_response(retried)})
            if usable_response(retried):
                response = retried
    try:
        result = json.loads(response["message"]["content"])
        if set(result) != {"e", "r"} or any(not isinstance(result[k], list) for k in ("e", "r")):
            raise ValueError("expected exactly two arrays: e and r")
    except (ValueError, KeyError, TypeError) as error:
        return [], [], [{"record": paper["id"], "reason": f"invalid model response: {error}",
                         "done_reason": response.get("done_reason")}]
    passages = {p["number"]: p for p in paper["passages"]}
    mentions, relations = {}, {}
    for k, expected in (("e", {"p", "k", "s"}), ("r", {"p", "k", "m", "t", "q"})):
        for item in result[k]:
            try:
                if not isinstance(item, dict) or set(item) != expected or type(item["p"]) is not int:
                    raise ValueError("invalid candidate shape")
                passage = passages[item["p"]]
                if k == "e":
                    kind = KINDS[item["k"]]
                    hits = spans(passage["text"], item["s"])
                    if not hits or normalize(item["s"]) in GENERIC:
                        raise ValueError("entity span is missing or generic")
                    for start, end in hits:
                        row = mention(passage, kind, start, end)
                        mentions[mention_key(row)] = row
                else:
                    kind, _ = RELATIONS[item["k"]]
                    row = bind_relation(passage, kind, item["m"], item["t"], item["q"])
                    relations[row["id"]] = row
                    for endpoint in (row["method"], row["target"]):
                        mentions.setdefault(mention_key(endpoint), endpoint)
            except (ValueError, KeyError, TypeError) as error:
                issues.append({"record": paper["id"], "item": item, "reason": str(error)})
    if response.get("done_reason") != "stop":
        issues.append({"record": paper["id"], "reason": "generation did not finish normally",
                       "done_reason": response.get("done_reason")})
    return list(mentions.values()), list(relations.values()), issues


def catalog():
    return [{**c, "canonical": normalize(c["name"]), "aliases": {normalize(a) for a in c["aliases"]},
             "pattern": re.compile(c["context"], re.I)} for c in read_json(DATA / "concepts.json")]


def match(mention_, context, entries, use_aliases, conflict=False):
    label, kind = normalize(mention_["surface"]), mention_["type"]
    if conflict:
        return {"scope": "unresolved", "reason": "multiple model types for the same occurrence"}
    possible = [c for c in entries if c["type"] == kind and
                (label == c["canonical"] or (use_aliases and label in c["aliases"]))]
    matches = [c for c in possible if c["pattern"].search(context)]
    if len(matches) == 1:
        candidate = matches[0]
        slug = re.sub(r"[^a-z0-9]+", "-", candidate["canonical"]).strip("-")
        return {"scope": "canonical", "id": f'{kind}:{slug}', "name": candidate["name"]}
    if possible or re.fullmatch(r"[A-Z][A-Z0-9]{1,5}", mention_["surface"]):
        return {"scope": "unresolved", "reason": "ambiguous identity or insufficient acronym context"}
    return {"scope": "local", "id": unique_id(kind + ":local", mention_key(mention_)), "name": mention_["surface"]}


def extract(corpus):
    settings = read_json(RAW / "run.json")
    entries = catalog()
    result = {"mentions": [], "relations": [], "rejections": []}
    for paper in corpus["papers"]:
        context = " ".join(p["text"] for p in paper["passages"])
        mentions, relations, issues = validated_output(paper, settings)
        same_location = Counter((m["passage_id"], m["start"], m["end"]) for m in mentions)
        for m in mentions:
            conflict = same_location[(m["passage_id"], m["start"], m["end"])] > 1
            result["mentions"].append({
                **m, "baseline": match(m, context, entries, False, conflict),
                "aliases": match(m, context, entries, True, conflict),
            })
        result["relations"].extend(relations)
        result["rejections"].extend(issues)
    return result


def export_csv(path, records, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


REVIEW_STATUSES = {"accepted", "rejected", "uncertain"}


def review_context(candidate, passage):
    return {
        "passage_id": passage["id"],
        "text": passage["text"],
        "quote": candidate["quote"],
        "qwen_proposal": {
            "method": candidate["method"]["surface"],
            "type": candidate["type"],
            "target": candidate["target"]["surface"],
        },
    }


def checked_graph(base, corpus, extraction, out, review_path=DATA / "source_review.json"):
    review = read_json(review_path)
    candidates = {r["id"]: r for r in extraction["relations"]}
    decisions = review["relations"]
    if set(candidates) != set(decisions):
        raise ValueError("Each structurally valid domain candidate must have one source-review decision.")
    if any(d["status"] not in REVIEW_STATUSES or not d["reason"] for d in decisions.values()):
        raise ValueError("Review decisions require a status and a reason.")
    passages = {p["id"]: (w, p) for w in corpus["papers"] for p in w["passages"]}
    for candidate_id, candidate in candidates.items():
        passage = passages[candidate["method"]["passage_id"]][1]
        if any(decisions[candidate_id].get(k) != v for k, v in review_context(candidate, passage).items()):
            raise ValueError(f"{candidate_id}: review text or proposal differs from the extraction")
    resolutions = {mention_key(m): m["aliases"] for m in extraction["mentions"]}
    concepts, edges = {}, {}

    def evidence(kind, source_id, target_id, passage_id, start, end, method, confidence):
        paper, p = passages[passage_id]
        edge_id = unique_id("fact", (kind, source_id, target_id, passage_id, start, end))
        edges[edge_id] = {"id": edge_id, "type": kind, "source": source_id, "target": target_id,
                          "work_id": paper["work_id"], "passage_id": passage_id,
                          "quote": p["text"][start:end], "quote_start": start, "quote_end": end,
                          "abstract_start": p["start"] + start, "abstract_end": p["start"] + end,
                          "provenance": paper["source_url"], "extraction_method": method,
                          "confidence": confidence, "status": "stated"}

    def add_mention(m, identity, method, confidence):
        if identity["scope"] == "unresolved":
            return None
        passage_id = m["passage_id"]
        work_id = passages[passage_id][0]["work_id"]
        node_id = identity["id"]
        properties = {"name": identity["name"], "scope": identity["scope"]}
        if identity["scope"] == "local":
            properties["work_id"] = work_id
        concepts.setdefault(node_id, {"id": node_id, "type": m["type"], "properties": properties})
        evidence("DISCUSSES", work_id, node_id, passage_id, m["start"], m["end"], method, confidence)
        return node_id

    # Keep unmatched standalone mentions available in the extraction artifact. The
    # graph uses canonical standalone mentions and the endpoints verified below.
    for m in extraction["mentions"]:
        if m["aliases"]["scope"] == "canonical":
            add_mention(m, m["aliases"], "Qwen and contextual alias matching", "exact_span")

    accepted = [(r, "Qwen relation search and Qwen source review"
                 if r.get("origin") == "relation_search" else "Qwen extraction and Qwen source review")
                for key, r in candidates.items() if decisions[key]["status"] == "accepted"]
    accepted_keys = {relation_key(row) for row, _ in accepted}
    for add in review["additions"]:
        if add["passage_id"] in corpus["holdout"]:
            raise ValueError("Graph corrections must not use a held-out evaluation passage.")
        p = passages[add["passage_id"]][1]
        if add.get("text") != p["text"]:
            raise ValueError(f'{p["id"]}: source-review addition text differs from the frozen passage')
        r = bind_relation(p, add["type"], add["method"], add["target"], add["quote"])
        status = add["status"]
        if status not in REVIEW_STATUSES or not add["reason"]:
            raise ValueError(f'{p["id"]}: supplemental candidates require a decision and reason')
        if status == "accepted" and relation_key(r) not in accepted_keys:
            accepted.append((r, "supplemental candidate accepted by Qwen source review"))

    entries = catalog()
    blocked = []
    for r, origin in accepted:
        head, tail = r["method"], r["target"]
        paper, p = passages[head["passage_id"]]
        context = " ".join(p_["text"] for p_ in paper["passages"])
        identities = []
        for m in (head, tail):
            identity = resolutions.get(mention_key(m))
            if identity is None or identity.get("reason") == "multiple model types for the same occurrence":
                identity = match(m, context, entries, True)
            identities.append(identity)
        if any(identity["scope"] == "unresolved" for identity in identities):
            blocked.append({"id": r["id"], "reason": "an endpoint identity remains unresolved"})
            continue
        source_id, target_id = (add_mention(m, identity, origin, "source_reviewed")
                                for m, identity in zip((head, tail), identities))
        evidence(r["type"], source_id, target_id, p["id"], r["quote_start"], r["quote_end"],
                 origin, "source_reviewed")

    graph = {**base, "schema_version": "2.0",
             "nodes": base["nodes"] + list(concepts.values()), "edges": base["edges"] + list(edges.values())}
    check_graph(graph, passages)
    import_dir = out / "neo4j_import"
    for filename, nodes, fields in (
        ("bibliographic_nodes.csv", base["nodes"], ("name", "title", "doi", "year", "source_url", "openalex_id", "work_type")),
        ("concepts.csv", concepts.values(), ("name", "scope", "work_id")),
    ):
        export_csv(import_dir / filename, ({**n["properties"], "id": n["id"], "type": n["type"]} for n in nodes),
                   ("id", "type", *fields))
    endpoints = ("id", "type", "source", "target", "provenance")
    export_csv(import_dir / "bibliographic_edges.csv", base["edges"], endpoints)
    export_csv(import_dir / "text_evidence.csv", edges.values(),
               (*endpoints, "work_id", "passage_id", "quote", "quote_start", "quote_end", "abstract_start",
                "abstract_end", "extraction_method", "confidence", "status"))
    write_json(out / "graph.json", graph)
    return graph, blocked


def check_graph(graph, passages):
    nodes = {node["id"]: node for node in graph["nodes"]}
    if len(nodes) != len(graph["nodes"]) or len({e["id"] for e in graph["edges"]}) != len(graph["edges"]):
        raise ValueError("Duplicate graph identifier.")
    original_abstracts = {row["openalex_id"]: row["abstract"] for row in csv_rows(TASK1 / "abstracts.csv")}
    for n in nodes.values():
        props = n["properties"]
        required = ("title", "year") if n["type"] == "Work" else ("name",)
        if not n["id"] or any(not props.get(k) for k in required):
            raise ValueError(f'Node with missing fields: {n["id"]}')
    discussed = {(e["work_id"], e["target"]) for e in graph["edges"] if e["type"] == "DISCUSSES"}
    for edge in graph["edges"]:
        source, target = (nodes[edge[field]]["type"] for field in ("source", "target"))
        kind = edge["type"]
        if kind in TASK1_TYPES:
            if (source, target) != TASK1_TYPES[kind] or not edge["provenance"]:
                raise ValueError(f'Invalid bibliographic edge: {edge["id"]}')
            continue
        paper, passage = passages[edge["passage_id"]]
        start, end = edge["quote_start"], edge["quote_end"]
        absolute_start, absolute_end = edge["abstract_start"], edge["abstract_end"]
        if any(not edge[field] for field in ("quote", "confidence", "extraction_method")) or edge["status"] != "stated":
            raise ValueError(f'Invalid provenance attributes: {edge["id"]}')
        if (edge["work_id"] != paper["work_id"] or edge["provenance"] != paper["source_url"]
            or passage["text"][start:end] != edge["quote"]
            or original_abstracts[paper["openalex_id"]][absolute_start:absolute_end] != edge["quote"]):
            raise ValueError(f'Quote or source mismatch: {edge["id"]}')
        if kind == "DISCUSSES":
            valid = source == "Work" and target in KINDS.values() and edge["source"] == paper["work_id"]
        else:
            valid = source == "Method" and target == TARGET_TYPES.get(kind) and all(
                (paper["work_id"], edge[k]) in discussed for k in ("source", "target"))
        if not valid:
            raise ValueError(f'Invalid edge direction or source work: {edge["id"]}')

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--out", type=Path, default=OUTPUT)
parser.add_argument("--candidates-only", action="store_true")
args = parser.parse_args()
out = args.out
review_path = DATA / "source_review.json"

subprocess.run([sys.executable, "-B", ROOT / "extract.py"], check=True)
corpus = read_json(DATA / "corpus.json")
extraction = extract(corpus)
write_json(out / "automatic_extraction.json", extraction)
print(f'{len(extraction["mentions"])} mentions, {len(extraction["relations"])} domain candidates, '
      f'{len(extraction["rejections"])} format or evidence rejections.')

if not args.candidates_only:
    if read_json(review_path).get("candidate_source") == "initial_and_relation_search":
        augmented = out / "augmented_extraction.json"
        subprocess.run([sys.executable, "-B", ROOT / "find_relations.py",
                        "--input", out / "automatic_extraction.json", "--out", augmented], check=True)
        extraction = read_json(augmented)
    base = read_json(TASK1 / "output" / "graph.json")
    graph, blocked = checked_graph(base, corpus, extraction, out, review_path)
    report = {"nodes": dict(Counter(n["type"] for n in graph["nodes"])),
              "edges": dict(Counter(e["type"] for e in graph["edges"])),
              "source_abstracts": len(corpus["papers"]), "excluded": len(corpus["excluded"]),
              "passages": sum(len(w["passages"]) for w in corpus["papers"]),
              "input_hashes": corpus["input_hashes"], "blocked_after_review": blocked,
              "checks": ["unique IDs", "required properties", "relationship types and directions",
                         "same-work domain paths", "verbatim evidence within passage and abstract"]}
    write_json(out / "graph_checks.json", report)
    print(report["nodes"], report["edges"])
