# Task 2 · Knowledge from OpenAlex abstracts

[Results](RESULTS.md) · [Interactive graph](output/knowledge_graph_interactive.html) · [Assignment](../docs/assignment.pdf) · [Proposal](../docs/project_proposal.pdf)

Qwen extracts methods, technologies and data problems from 77 abstracts. Each text-derived link retains the source URL, passage, quote and character offsets.

## Requirements

Run all commands from the **repository root** with Python 3.10+ and the standard library. The `-B` flag skips Python bytecode files.

| Mode | Required inputs |
|---|---|
| All runs | [Frozen abstracts](../Task1/abstracts.csv), [base graph](../Task1/output/graph.json), [catalog](data/concepts.json), [reference](data/reference.json), [review and supplemental proposals](data/source_review.json) |
| Offline replay | Saved calls in `Task2/data/qwen/`, `qwen_relation_search/` and `qwen_review/` |
| Model inference | Local Ollama at `127.0.0.1:11434` with `qwen3:4b` |
| HTML | Bundled template and vis-network assets |
| Cypher queries only | Neo4j with dynamic labels and relationship types, tested on 2026.10.1 |

## 1. Quick offline rebuild

Use this to reproduce the published graph, scores, CSVs and HTML with the saved review. No model server or database is required.

~~~powershell
python -B Task2/build_graph.py
python -B Task2/evaluate.py
python -B Task2/render_graph.py
~~~

The builder runs `extract.py` to prepare the corpus and replays `find_relations.py` for the combined review. It reads the saved review decisions.

## 2. Step-by-step offline replay

Use this to regenerate the review as well. The first command is optional because the builder also prepares the corpus.

~~~powershell
python -B Task2/extract.py
python -B Task2/build_graph.py --candidates-only
python -B Task2/find_relations.py
python -B Task2/review.py
python -B Task2/build_graph.py
python -B Task2/evaluate.py
python -B Task2/render_graph.py
~~~

| Script or mode | Operation | Main output |
|---|---|---|
| [extract.py](extract.py) | Split abstracts, retain offsets and select 16 evaluation passages | `data/corpus.json` |
| [build_graph.py](build_graph.py) `--candidates-only` | Validate first-pass phrases and quotes, apply both matching policies | `output/automatic_extraction.json` |
| [find_relations.py](find_relations.py) | Search full abstracts with mention hints, anchor pairs and remove duplicates | `output/augmented_extraction.json` |
| [review.py](review.py) | Classify endpoint pairs without showing the proposed relation type | `data/source_review.json` |
| [build_graph.py](build_graph.py) | Link accepted pairs, verify evidence and export the graph | `output/graph.json`, `graph_checks.json`, `neo4j_import/` |
| [evaluate.py](evaluate.py) | Compare predictions with reference spans, identities and links | `output/metrics.json`, `evaluation_errors.json`, `relation_search_metrics.json` |
| [render_graph.py](render_graph.py) | Group evidence by source, relation and target | `output/knowledge_graph_interactive.html` |

## 3. Run or resume Qwen

Start Ollama and check `ollama list`. If the model is missing, run `ollama pull qwen3:4b`. The recorded run used Ollama 0.40.19. Resume requires compatible model digests, settings and inputs.

~~~powershell
python -B Task2/extract.py --ollama --workers 2
python -B Task2/build_graph.py --candidates-only
python -B Task2/find_relations.py --ollama
python -B Task2/review.py --ollama
python -B Task2/build_graph.py
python -B Task2/evaluate.py
python -B Task2/render_graph.py
~~~

| Goal | Preparation |
|---|---|
| Resume a partial run | Keep existing records. `--ollama` requests missing responses and reuses matching records. |
| Generate every response again | In a separate project copy, omit the three saved-call folders listed above, including their manifests. Keep `data/source_review.json` for its five supplemental proposals. Run the full sequence above. New predictions may differ. |
| Repeat the original 27-concept comparison | In a separate copy, replace `Task2/data/concepts.json` with `Task2/output/before_catalog_expansion/concepts.json` and run section 1. Compare with the [original scores](output/before_catalog_expansion/metrics.json). |

## 4. Run individual stages

| Script | Options and prerequisites |
|---|---|
| `extract.py` | `--ollama` enables inference. `--workers N` sets parallel calls, default 2. |
| `build_graph.py` | `--out DIR` sets the output directory. `--candidates-only` stops after first-pass validation. |
| `find_relations.py` | `--input FILE` selects first-pass candidates. `--out FILE` sets the combined extraction. |
| `review.py` | `--extraction FILE` selects candidates. `--out FILE` sets the review destination. The builder reads `Task2/data/source_review.json`. |
| `evaluate.py` | `--out DIR` reads extraction and graph checks there and writes scores there. `--review FILE` selects review decisions. |
| `render_graph.py` | `--graph FILE` selects graph JSON. `--html FILE` sets the destination. |

To keep generated graph outputs separate, run the following commands. Corpus preparation still updates `Task2/data/corpus.json`.

~~~powershell
python -B Task2/build_graph.py --out Task2/output_alt
python -B Task2/evaluate.py --out Task2/output_alt
python -B Task2/render_graph.py --graph Task2/output_alt/graph.json --html Task2/output_alt/graph.html
~~~

## 5. Verify the result

| Check | Expected with the saved calls and 58 concepts |
|---|---|
| Corpus | 77 abstracts, 302 passages, 16 evaluation passages |
| Extraction | 958 initial mentions, 84 initial relations, 335 additional relations |
| Graph | 926 nodes, 1,137 relationship records, 1,130 grouped HTML links |
| Scores | First-pass mention F1 27.45%, final domain-relation F1 26.09% |

Open the HTML locally. Select an edge to inspect its quotes. Enable **Include bibliography** for authors and venues.

## 6. Reproduce the six Neo4j queries

1. Copy all four [CSV exports](output/neo4j_import/) into the Neo4j import directory. Start with an empty database to avoid obsolete concept IDs.
2. Run section A of [init_neo4j.cypher](init_neo4j.cypher), then [queries.cypher](queries.cypher). Compare with the [before rows](output/queries/before/).
3. Run section B and repeat the six queries. Compare with the [after rows](output/queries/after/).
4. Repeat A and B on the same database. Counts and query rows should match the [verification report](output/queries/verification.json).

For the complete graph only, run A and B consecutively. Q5 and Q6 require section B.
