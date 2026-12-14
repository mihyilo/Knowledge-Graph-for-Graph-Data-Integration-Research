"""Score the two automatic matching policies on the frozen reference passages."""

import argparse
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
TARGET_TYPES = {"USES": "Technology", "ADDRESSES": "DataProblem"}


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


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


def mention(passage, kind, start, end):
    return {"passage_id": passage["id"], "type": kind, "start": start, "end": end,
            "surface": passage["text"][start:end]}


def reference(corpus):
    passages = {p["id"]: p for w in corpus["papers"] for p in w["passages"]}
    annotations = read_json(DATA / "reference.json")["passages"]
    if set(annotations) != set(corpus["holdout"]):
        raise ValueError("Reference must cover precisely the frozen holdout.")
    mentions, relations = {}, {}
    for pid, row in annotations.items():
        p = passages[pid]
        if row.get("text") != p["text"]:
            raise ValueError(f"{pid}: reference text differs from the frozen source passage")
        indexed = []
        for kind, surface, identity, *extra in row["e"]:
            occurrence = extra[0] if extra else 1
            hits = spans(p["text"], surface)
            if not 1 <= occurrence <= len(hits):
                raise ValueError(f"{pid}: reference span not found: {surface}")
            item = {**mention(p, kind, *hits[occurrence - 1]), "identity": identity}
            key = mention_key(item)
            if key in mentions:
                raise ValueError(f"{pid}: repeated reference mention: {surface}")
            indexed.append(item)
            mentions[key] = item
        for kind, first, second, quote in row["r"]:
            if not (1 <= first <= len(indexed) and 1 <= second <= len(indexed)):
                raise ValueError(f"{pid}: reference endpoint index out of range")
            head, tail = indexed[first - 1], indexed[second - 1]
            hits = [(a, b) for a, b in spans(p["text"], quote)
                    if a <= min(head["start"], tail["start"]) and b >= max(head["end"], tail["end"])]
            if len(hits) != 1 or head["type"] != "Method" or tail["type"] != TARGET_TYPES[kind]:
                raise ValueError(f"{pid}: reference quote or endpoint types do not match: {quote}")
            item = {"type": kind, "method": head, "target": tail, "quote": quote,
                    "quote_start": hits[0][0], "quote_end": hits[0][1]}
            key = relation_key(item)
            if key in relations:
                raise ValueError(f"{pid}: repeated reference relation")
            relations[key] = item
    return mentions, relations


def scores(expected, predicted):
    tp, fp, fn = len(expected & predicted), len(predicted - expected), len(expected - predicted)
    return {"TP": tp, "FP": fp, "FN": fn, "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "F1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None}


def canonical_correct(identity, expected):
    if expected == "@local":
        return identity["scope"] == "local"
    return identity["scope"] == "canonical" and normalize(identity["name"]) == normalize(expected)


def summarize(truth_m, pred_m, truth_r, pred_r):
    result = {"entities": scores(truth_m, pred_m)}
    for kind in TARGET_TYPES:
        result[kind] = scores({r for r in truth_r if r[0] == kind}, {r for r in pred_r if r[0] == kind})
    result["domain_relationships"] = scores(truth_r, pred_r)
    result["DISCUSSES"] = scores(truth_m, pred_m)
    result["all_relationships"] = scores(truth_r | {("DISCUSSES", m) for m in truth_m},
                                         pred_r | {("DISCUSSES", m) for m in pred_m})
    return result


def evaluate(corpus, extraction):
    gold_m, gold_r = reference(corpus)
    heldout = set(corpus["holdout"])
    model_m = {mention_key(m): m for m in extraction["mentions"] if m["passage_id"] in heldout}
    model_r = {}
    for row in extraction["relations"]:
        if row["method"]["passage_id"] not in heldout:
            continue
        key = relation_key(row)
        expected = gold_r.get(key)
        covers = bool(expected and row["quote_start"] <= expected["quote_start"]
                      and row["quote_end"] >= expected["quote_end"])
        if (key, covers) not in model_r:
            model_r[key, covers] = row
    # One relationship is scored per pair of endpoints and type. Multiple quotes
    # count once, with a successful quote taking precedence over a weaker quote.
    for key in list(model_r):
        if not key[1] and (key[0], True) in model_r:
            del model_r[key]
    reference_r = {(key, True): value for key, value in gold_r.items()}
    detection = summarize(set(gold_m), set(model_m), {(*k, valid) for k, valid in reference_r},
                          {(*k, valid) for k, valid in model_r})
    metrics = {"holdout_passages": len(heldout), "reference_mentions": len(gold_m),
               "reference_domain_relationships": dict(Counter(key[0] for key in gold_r)),
               "detection_both_policies": detection}
    errors = {
        "missed_mentions": [gold_m[k] for k in sorted(gold_m.keys() - model_m.keys())],
        "incorrect_mentions": [model_m[k] for k in sorted(model_m.keys() - gold_m.keys())],
        "missed_domain_relationships": [reference_r[k] for k in sorted(reference_r.keys() - model_r.keys())],
        "incorrect_domain_relationships": [model_r[k] for k in sorted(model_r.keys() - reference_r.keys())],
        "identity": {},
    }

    checkable = {k: m for k, m in gold_m.items() if m["identity"] is not None}
    for name in ("baseline", "aliases"):
        counts = dict.fromkeys(("checked", "correct", "wrong", "unresolved", "aligned_canonical",
                                "correct_canonical", "wrong_canonical", "canonical_routed_local",
                                "canonical_unresolved", "unresolved_all_predictions"), 0)
        differences = []
        identity_correct = set()
        for key, prediction in model_m.items():
            resolved = prediction[name]
            scope = resolved["scope"]
            if scope == "unresolved":
                counts["unresolved_all_predictions"] += 1
            if key not in checkable:
                continue
            expected = checkable[key]["identity"]
            correct = canonical_correct(resolved, expected)
            counts["checked"] += 1
            counts["correct" if correct else "unresolved" if scope == "unresolved" else "wrong"] += 1
            if expected != "@local":
                counts["aligned_canonical"] += 1
                category = ("correct_canonical" if correct else "canonical_routed_local" if scope == "local"
                            else "canonical_unresolved" if scope == "unresolved" else "wrong_canonical")
                counts[category] += 1
            if correct:
                identity_correct.add(key)
            else:
                differences.append({"prediction": prediction, "expected_identity": expected})
        linked_m = {k for k, v in model_m.items() if v[name]["scope"] != "unresolved" and
                    (k not in gold_m or k in checkable)}
        predicted_m = {(k, k in identity_correct) for k in linked_m}
        linked_r = {(*key, supported and key[1] in identity_correct and key[2] in identity_correct)
                    for key, supported in model_r if set(key[1:]) <= linked_m}
        expected_r = {(*key, True) for key in gold_r if set(key[1:]) <= checkable.keys()}
        metrics[name] = {"matching": counts, "identity_aware": summarize(
            {(k, True) for k in checkable}, predicted_m, expected_r, linked_r)}
        errors["identity"][name] = differences
    return metrics, errors


def evaluate_relation_search(corpus, first, augmented, review, graph_checks):
    accepted = {k for k, row in review["relations"].items() if row["status"] == "accepted"}
    blocked = {row["id"] for row in graph_checks["blocked_after_review"]}
    candidates = augmented["relations"]
    if {r["id"] for r in candidates} != set(review["relations"]):
        raise ValueError("The source review does not cover the augmented extraction.")
    _, gold = reference(corpus)
    stages = (
        ("initial_extraction", first),
        ("after_relation_search", augmented),
        ("after_source_review", {**augmented, "relations": [r for r in candidates if r["id"] in accepted]}),
        ("linked_graph", {**augmented, "relations": [r for r in candidates if r["id"] in accepted - blocked]}),
    )
    result = {"relation_search": augmented["relation_search"],
              "candidate_counts": {"initial": len(first["relations"]), "combined": len(candidates),
                                   "accepted_by_source_review": len(accepted),
                                   "graph_linked": len(accepted - blocked)},
              "stages": {}}
    for name, extraction in stages:
        metrics, errors = evaluate(corpus, extraction)
        missed = {relation_key(row) for row in errors["missed_domain_relationships"]}
        result["stages"][name] = {
            "detection": metrics["detection_both_policies"],
            "matched_reference_relations": [row for key, row in gold.items() if key not in missed],
            "missed_reference_relations": errors["missed_domain_relationships"],
            "incorrect_domain_relationships": errors["incorrect_domain_relationships"],
        }
    return result

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--out", type=Path, default=OUTPUT)
parser.add_argument("--review", type=Path, default=DATA / "source_review.json")
args = parser.parse_args()
corpus = read_json(DATA / "corpus.json")
initial = read_json(args.out / "automatic_extraction.json")
metrics, errors = evaluate(corpus, initial)
write_json(args.out / "metrics.json", metrics)
write_json(args.out / "evaluation_errors.json", errors)
augmented = args.out / "augmented_extraction.json"
if augmented.exists():
    review = read_json(args.review)
    if review.get("candidate_source") == "initial_and_relation_search":
        report = evaluate_relation_search(corpus, initial, read_json(augmented), review,
                                          read_json(args.out / "graph_checks.json"))
        write_json(args.out / "relation_search_metrics.json", report)
        for stage, row in report["stages"].items():
            print(stage, row["detection"]["domain_relationships"])
for method in ("baseline", "aliases"):
    print(method, metrics[method]["matching"])
