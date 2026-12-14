// Copy the four CSVs from output/neo4j_import/ to the Neo4j import directory.
// Run A and queries.cypher for the before-expansion results. Then run B and
// queries.cypher again. To import the full graph directly, run both sections.

// A. Bibliography
CREATE CONSTRAINT task2_bibliographic_id IF NOT EXISTS FOR (n:Bibliographic) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT work_id IF NOT EXISTS FOR (n:Work) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT person_id IF NOT EXISTS FOR (n:Person) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT venue_id IF NOT EXISTS FOR (n:Venue) REQUIRE n.id IS UNIQUE;

LOAD CSV WITH HEADERS FROM 'file:///bibliographic_nodes.csv' AS row
WITH row WHERE row.type IN ['Work', 'Person', 'Venue']
MERGE (n:$(row.type) {id: row.id})
SET n:Bibliographic, n.name = row.name, n.title = row.title,
    n.year = toInteger(row.year), n.doi = row.doi, n.source_url = row.source_url,
    n.openalex_id = row.openalex_id, n.work_type = row.work_type;

LOAD CSV WITH HEADERS FROM 'file:///bibliographic_edges.csv' AS row
MATCH (w:Work {id: row.source}), (t:Bibliographic {id: row.target})
WHERE (row.type = 'AUTHORED_BY' AND t:Person) OR (row.type = 'PUBLISHED_IN' AND t:Venue)
MERGE (w)-[r:$(row.type)]->(t)
SET r.id = row.id, r.provenance = row.provenance;

// B. Text enrichment
CREATE CONSTRAINT task2_concept_id IF NOT EXISTS FOR (n:Concept) REQUIRE n.id IS UNIQUE;

LOAD CSV WITH HEADERS FROM 'file:///concepts.csv' AS row
WITH row WHERE row.type IN ['Method', 'Technology', 'DataProblem']
MERGE (n:Concept {id: row.id})
SET n:$(row.type), n.name = row.name, n.scope = row.scope, n.work_id = row.work_id;

LOAD CSV WITH HEADERS FROM 'file:///text_evidence.csv' AS row
MATCH (s {id: row.source}), (t:Concept {id: row.target}), (w:Work {id: row.work_id})
WHERE (row.type = 'DISCUSSES' AND s = w)
   OR (row.type = 'USES' AND s:Method AND t:Technology)
   OR (row.type = 'ADDRESSES' AND s:Method AND t:DataProblem)
MERGE (s)-[r:$(row.type) {id: row.id}]->(t)
SET r.work_id = w.id, r.passage_id = row.passage_id, r.quote = row.quote,
    r.quote_start = toInteger(row.quote_start), r.quote_end = toInteger(row.quote_end),
    r.abstract_start = toInteger(row.abstract_start), r.abstract_end = toInteger(row.abstract_end),
    r.provenance = row.provenance, r.extraction_method = row.extraction_method,
    r.confidence = row.confidence, r.status = row.status;
