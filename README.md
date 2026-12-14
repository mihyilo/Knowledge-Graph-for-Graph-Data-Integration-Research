# OpenAlex knowledge graph for data integration

The graph covers 100 OpenAlex publications. In Task 2, local Qwen3 4B extracted methods, technologies and data problems from 77 abstracts and reviewed the proposed relationships.

The enriched graph contains **926 nodes and 1,137 relationship records**. On 16 evaluation passages, F1 reached **27.45%** for first-pass mention detection and **26.09%** for final domain relations.

| Material | Location |
|---|---|
| Assignment and project scope | [Assignment](docs/assignment.pdf) · [Project proposal](docs/project_proposal.pdf) |
| Task 1 bibliographic graph | [Data, build steps and Neo4j import](Task1/README.md) · [Interactive graph](Task1/output/knowledge_graph_interactive.html) |
| Task 2 enriched graph | [Run modes and Neo4j import](Task2/README.md) · [Results](Task2/RESULTS.md) · [Interactive graph](Task2/output/knowledge_graph_interactive.html) |
| Saved Cypher answers | [Before text enrichment](Task2/output/queries/before/) · [After text enrichment](Task2/output/queries/after/) |

## Offline rebuild

Run from the repository root with Python 3.10+. The saved Qwen responses are included.

~~~powershell
python -B Task1/build_graph.py
python -B Task2/build_graph.py
python -B Task2/evaluate.py
python -B Task2/render_graph.py
~~~
