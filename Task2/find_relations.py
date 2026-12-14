"""Find omitted domain relations in a separate pass over full abstracts."""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
MODEL = "qwen3:4b"
RELATIONS = {"U": ("USES", "Technology"), "A": ("ADDRESSES", "DataProblem")}
TARGET_TYPES = dict(RELATIONS.values())
GENERIC = {"data", "method", "approach", "framework", "system", "technology", "model",
           "our approach", "our method", "the method", "this method", "study", "research"}


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def ollama(route, payload=None):
    request = Request("http://127.0.0.1:11434" + route,
                      data=json.dumps(payload).encode() if payload is not None else None,
                      headers={"Content-Type": "application/json"})
    with build_opener(ProxyHandler({})).open(request, timeout=360) as response:
        return json.load(response)


def object_schema(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


STRING = {"type": "string"}
PASSAGE = {"type": "integer", "minimum": 1}
RECORDS = DATA / "qwen_relation_search"
OPTIONS = {"temperature": 0, "seed": 1203, "num_ctx": 16384, "num_predict": 3600}
RETRY = {**OPTIONS, "num_ctx": 16384, "num_predict": 7000}
FORMAT = object_schema(r={"type": "array", "items": object_schema(
    p=PASSAGE, k={"enum": ["A", "U"]}, m=STRING, t=STRING)})
PROMPT = """Search an entire research abstract for directed data-integration and graph-processing relations.
Read every numbered passage, including those without mention hints. Hints are noisy and incomplete.
Use them as candidate phrases, correct mistaken roles, and find an endpoint directly in the text if needed.
Return relations only. Each result contains p (passage number), k (A or U), m (method), t (target).

A = ADDRESSES. The method is described as intended for, or enabling, the task named by the target.
Design phrases such as 'framework for', 'to', 'enables' and 'addressing' express a purpose.
For coordinated lists, return a separate result for each stated task and include the overarching purpose.
U = USES. The method or functional role employs a technology, standard, software component,
or concrete representation. A technology can implement a role even when the technology comes first.
An obstacle motivating an activity, input data, a benchmark comparison and a bare list of technologies
do not establish either relation. Attribute an objective to the method that actually addresses it.

Example: 'We present ArchiveJoin, a framework for integrating inventories, addressing identifier alignment,
format conversion and duplicate removal.' Return four A relations from ArchiveJoin, one to each task.
Example: 'DuckDB acts as a gateway for retrieving legacy records.' Return gateway U DuckDB and
gateway A retrieving legacy records. Legacy records are input rather than a technology.
Example: 'A major obstacle in merging logs is incompatible units.' Return no relation for that sentence.

Copy both endpoint phrases literally and separately from the same numbered passage.
Use the name as written in the sentence. Do not join the name and a parenthetical acronym into one phrase.
Use the exact task phrase, omitting connecting words such as 'for', 'to', or 'enables'.
Do not fabricate an endpoint to connect a pronoun or copy a phrase from a different passage.
Use all the passages as context and return every supported pair, or an empty array when none is supported."""

SENTENCE_GAP = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9“"])')


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def relation_request(paper, hints, options):
    source = {"title": paper["title"], "passages": [
        {"p": p["number"], "text": p["text"], "mentions": hints[p["id"]]} for p in paper["passages"]]}
    return {"model": MODEL, "think": False, "stream": False, "options": options, "format": FORMAT,
            "messages": [{"role": "system", "content": PROMPT},
                         {"role": "user", "content": json.dumps(source, ensure_ascii=False)}]}


def decoded(response):
    if response.get("model") != MODEL or response.get("done_reason") != "stop" or not response.get("done"):
        raise ValueError(f'Unfinished relation search: {response.get("done_reason")}')
    payload = json.loads(response["message"]["content"])
    if not isinstance(payload, dict) or set(payload) != {"r"} or not isinstance(payload["r"], list):
        raise ValueError("Expected one array of relations.")
    return payload["r"]


def response_for(paper, hints, online):
    for attempt, options in enumerate((OPTIONS, RETRY), 1):
        req = relation_request(paper, hints, options)
        path = RECORDS / f'{paper["id"]}-{attempt}.json'
        if path.exists():
            saved = read_json(path)
            if saved["request"] != req:
                raise ValueError(f"{path.name}: saved request differs from the frozen source and hints.")
        elif online:
            response = ollama("/api/chat", req)
            saved = {"request": req, "response": response,
                     "received_at_utc": datetime.now(timezone.utc).isoformat()}
            write_json(path, saved)
            print(f'{paper["id"]} attempt {attempt}: {response.get("eval_count", "?")} generated tokens '
                  f'({response.get("done_reason")})', flush=True)
        else:
            raise ValueError(f"{path.name}: missing response. Run with --ollama to record it.")
        try:
            return decoded(saved["response"])
        except (ValueError, KeyError, TypeError):
            if attempt == 2:
                raise


def endpoint_spans(text, phrase):
    if not isinstance(phrase, str) or not phrase.strip():
        return []
    phrase = phrase.strip()
    exact = spans(text, phrase)
    if exact:
        return exact
    pattern = r"\s+".join(re.escape(word) for word in phrase.split())
    prefix = r"(?<!\w)" if phrase[0].isalnum() else ""
    suffix = r"(?!\w)" if phrase[-1].isalnum() else ""
    return [match_.span() for match_ in re.finditer(prefix + pattern + suffix, text, re.I)]


def bind_search_result(passage, kind, method, target):
    text = passage["text"]
    cuts = [0, *(gap.end() for gap in SENTENCE_GAP.finditer(text)), len(text)]
    options = {}
    for ms, me in endpoint_spans(text, method):
        for ts, te in endpoint_spans(text, target):
            if max(ms, ts) < min(me, te):
                continue
            start = max(cut for cut in cuts if cut <= min(ms, ts))
            end = min(cut for cut in cuts if cut >= max(me, te))
            quote = text[start:end].strip()
            try:
                row = bind_relation(passage, kind, text[ms:me], text[ts:te], quote)
            except ValueError:
                continue
            options[row["id"]] = row
    if not options:
        raise ValueError("Could not anchor both endpoint phrases to one unambiguous source quote.")
    ordered = sorted(options.values(), key=lambda row: len(row["quote"]))
    if len(ordered) > 1 and len(ordered[0]["quote"]) == len(ordered[1]["quote"]):
        raise ValueError("The endpoint phrases have more than one equally short source quote.")
    return ordered[0]


def merge_results(corpus, baseline, responses):
    existing = {relation_key(row) for row in baseline["relations"]}
    mentions = {mention_key(m): m for m in baseline["mentions"]}
    entries = catalog()
    added, rejected = {}, []
    duplicate_count = 0
    for paper, raw_rows in zip(corpus["papers"], responses, strict=True):
        by_number = {p["number"]: p for p in paper["passages"]}
        context = " ".join(p["text"] for p in paper["passages"])
        for item in raw_rows:
            try:
                if not isinstance(item, dict) or set(item) != {"p", "k", "m", "t"} or type(item["p"]) is not int:
                    raise ValueError("Invalid relation search candidate shape.")
                row = bind_search_result(by_number[item["p"]], RELATIONS[item["k"]][0], item["m"], item["t"])
            except (ValueError, KeyError, TypeError) as error:
                rejected.append({"record": paper["id"], "item": item, "reason": str(error)})
                continue
            key = relation_key(row)
            if key in existing or key in added:
                duplicate_count += 1
                continue
            added[key] = {**row, "origin": "relation_search"}
            for m in (row["method"], row["target"]):
                mentions.setdefault(mention_key(m), {
                    **m, "baseline": match(m, context, entries, False),
                    "aliases": match(m, context, entries, True),
                })
    counts = Counter(row["type"] for row in added.values())
    print(f"{len(added)} new candidates {dict(counts)}, {duplicate_count} duplicates, "
          f"{len(rejected)} rejected by source anchoring.")
    return {"mentions": list(mentions.values()), "relations": baseline["relations"] + list(added.values()),
            "rejections": baseline["rejections"] + rejected,
            "relation_search": {"new_relations": dict(counts), "duplicates": duplicate_count,
                                "rejections": len(rejected)}}


def generate(corpus, baseline, online):
    manifest = RECORDS / "run.json"
    settings = {"model": MODEL, "think": False, "options": OPTIONS, "retry_options": RETRY,
                "schema": FORMAT, "system_prompt": PROMPT}
    if online:
        installed = next((model for model in ollama("/api/tags")["models"] if model["name"] == MODEL), None)
        if installed is None:
            raise ValueError(f"{MODEL} is missing from local Ollama")
        runtime = {**settings, "digest": installed["digest"], "ollama": ollama("/api/version")["version"]}
        if manifest.exists() and read_json(manifest) != runtime:
            raise ValueError("Ollama relation search settings differ from the recorded run.")
        write_json(manifest, runtime)
    saved = read_json(manifest)
    if any(saved.get(key) != value for key, value in settings.items()):
        raise ValueError("Saved relation search settings differ from the current configuration.")
    hints = defaultdict(list)
    for m in baseline["mentions"]:
        entry = {"type": m["type"], "surface": m["surface"]}
        if entry not in hints[m["passage_id"]]:
            hints[m["passage_id"]].append(entry)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda p: response_for(p, hints, online), corpus["papers"]))
    return merge_results(corpus, baseline, responses)

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--ollama", action="store_true", help="run or resume local relation search")
parser.add_argument("--input", type=Path, default=OUTPUT / "automatic_extraction.json")
parser.add_argument("--out", type=Path, default=OUTPUT / "augmented_extraction.json")
args = parser.parse_args()
write_json(args.out, generate(read_json(DATA / "corpus.json"),
                              read_json(args.input), args.ollama))
