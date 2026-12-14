# Task 2 results

**926 nodes · 1,137 relationship records · 27.45% mention F1 · 26.09% final domain-relation F1**

## 1. Corpus and model runtime

| OpenAlex snapshot | Count |
|---|---:|
| Works on graph data integration, 2018–2025 | 100 |
| With / without abstracts | 77 / 23 |
| Passages | 302 |
| Evaluation passages from distinct works | 16 |
| Reference mentions, canonical / local | 54 / 4 |
| Reference relations, ADDRESSES / USES | 10 / 1 |

**Qwen3 4B · Ollama 0.40.19 · 1 December 2026 · Moscow time (UTC+3)**

| Recorded batch | Calls | Start | End | Approx. elapsed |
|---|---:|---:|---:|---:|
| Initial extraction, including 6 retries | 83 | 11:29:27 | 11:41:34 | 12:07 |
| Review of initial and supplemental pairs | 54 | 13:00:26 | 13:02:32 | 02:06 |
| Additional relation search | 77 | 13:20:36 | 13:25:29 | 04:53 |
| Review of additional pairs | 164 | 13:25:39 | 13:31:03 | 05:24 |
| **Total excluding gaps** | **378** | | | **24:30** |

Each interval runs from the earliest estimated request start to the last response. Start times use receipt timestamps minus Ollama request durations. Parallel calls overlap.

## 2. Extraction and review across 77 abstracts

| Stage | Mentions | ADDRESSES | USES | Relation candidates |
|---|---:|---:|---:|---:|
| Initial extraction | 958 | 72 | 12 | 84 |
| Additional search, new only | 186 | 294 | 41 | 335 |
| **Combined** | **1,144** | **366** | **53** | **419** |

Initial validation logged 166 issues and retry events. The second pass discarded 20 duplicates and 153 proposals that could not be anchored to the source.

| Candidate source | Proposed | Accepted | Rejected | Uncertain | In graph |
|---|---:|---:|---:|---:|---:|
| Initial extraction | 84 | 53 | 23 | 8 | 48 |
| Additional search | 335 | 154 | 129 | 52 | 150 |
| **Automatic subtotal** | **419** | **207** | **152** | **60** | **198** |
| Supplemental proposals | 5 | 4 | 0 | 1 | 4 |
| **Total** | **424** | **211** | **152** | **61** | **202** |

Nine accepted pairs had unresolved endpoints. Supplemental proposals are excluded from evaluation.

## 3. Evaluation on 16 passages

Scores are micro-averaged. Mentions require exact spans and types. Relations also require matching direction, endpoints and evidence covering the reference quote. Independent human verification of the AI-assisted reference is pending.

### Domain relations by stage

| Stage | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| Initial extraction | 0 | 0 | 11 | — | 0% | 0% |
| After additional search | 5 | 15 | 6 | 25.00% | 45.45% | 32.26% |
| After Qwen review | 3 | 9 | 8 | 25.00% | 27.27% | 26.09% |
| **Final graph** | **3** | **9** | **8** | **25.00%** | **27.27%** | **26.09%** |

All five matches came from one paper. Review removed six false positives and two true positives. Initial precision is undefined because no domain relations were predicted on these passages.

### First-pass matching before and after catalog expansion

| Measure | Before · 27 concepts | After · 58 concepts |
|---|---:|---:|
| Mention detection F1 | 27.45% | 27.45% |
| Correct identities, canonical spelling | 1/14 | 4/14 |
| Correct identities, aliases enabled | 2/14 | 14/14 |
| Entity F1, canonical spelling | 1.96% | 7.84% |
| **Entity F1, aliases enabled** | **3.92%** | **27.45%** |
| All relations F1 including DISCUSSES, canonical spelling | 1.77% | 7.08% |
| All relations F1 including DISCUSSES, aliases enabled | 3.54% | 24.78% |
| Full graph nodes | 922 | 926 |
| Full graph relationship records | 1,129 | 1,137 |

Both runs used identical Qwen outputs. The expanded catalog uses reference labels and aliases, so its matching scores measure known vocabulary. Qwen still missed 44 of 58 mentions.

| Current first-pass measure | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| Mention detection | 14 | 30 | 44 | 31.82% | 24.14% | 27.45% |
| Entity identity, canonical spelling | 4 | 40 | 54 | 9.09% | 6.90% | 7.84% |
| Entity identity, aliases enabled | 14 | 30 | 44 | 31.82% | 24.14% | 27.45% |

## 4. Graph before and after text enrichment

| Measure | Before | Added | After |
|---|---:|---:|---:|
| Nodes | 579 | 347 | **926** |
| Relationship records | 556 | 581 | **1,137** |

| Added node type | Count | Added relation type | Count |
|---|---:|---|---:|
| Method | 142 | DISCUSSES | 379 |
| Technology | 21 | USES | 13 |
| DataProblem | 184 | ADDRESSES | 189 |

The HTML groups evidence into 1,130 directed links. All text quotes matched their source passages and abstracts.

## 5. Neo4j query rows before and after text enrichment

| Query | Before | After | Finding |
|---|---:|---:|---|
| Q1. Works by Ana-Maria Ghiran | 1 | 1 | One 2021 publication |
| Q2. Work counts by year | 8 | 8 | 100 works across eight years |
| Q3. Work counts by venue | 64 | 64 | 95 works with a venue, five without |
| Q4. Authors of distinct works at a shared venue | 1,983 | 1,983 | Paths through works and venues, with possible repeated author pairs |
| Q5. Ghiran’s methods for heterogeneous-source integration | 0 | 1 | GraphQL proxy for retrieving data from heterogeneous sources |
| Q6. Methods using RDF or GraphQL | 0 | 1 | RDF graphs holding data from non-graph sources, no linked problem |

Neo4j 2026.10.1 reproduced all six result sets and all graph records after repeat import. Expanding the catalog from 27 to 58 concepts left every query row unchanged.
