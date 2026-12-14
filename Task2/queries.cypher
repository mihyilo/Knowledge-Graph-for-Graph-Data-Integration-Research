// Q1. Which works in the sample were authored by Ana-Maria Ghiran?
MATCH (w:Work)-[:AUTHORED_BY]->(p:Person {name: 'Ana-Maria Ghiran'})
RETURN w.id AS work_id, w.title AS title, w.doi AS doi, w.year AS year
ORDER BY work_id;

// Q2. How many works are recorded for each publication year?
MATCH (w:Work)
RETURN w.year AS year, count(w) AS works
ORDER BY year;

// Q3. How many works are linked to each venue?
MATCH (w:Work)-[:PUBLISHED_IN]->(v:Venue)
RETURN v.id AS venue_id, v.name AS venue, count(w) AS works
ORDER BY works DESC, venue_id;

// Q4. Which different authors published distinct works in the same venue?
MATCH (a:Person)<-[:AUTHORED_BY]-(x:Work)-[:PUBLISHED_IN]->(v:Venue)
      <-[:PUBLISHED_IN]-(y:Work)-[:AUTHORED_BY]->(b:Person)
WHERE a.id < b.id AND x.id <> y.id
RETURN a.id AS author_1_id, a.name AS author_1, b.id AS author_2_id, b.name AS author_2,
       v.id AS venue_id, v.name AS venue, x.id AS work_1_id, x.title AS work_1,
       y.id AS work_2_id, y.title AS work_2
ORDER BY venue_id, author_1_id, author_2_id, work_1_id, work_2_id;

// Q5. Which works by the selected author describe a method for heterogeneous-source integration?
MATCH (p:Person {name: 'Ana-Maria Ghiran'})<-[:AUTHORED_BY]-(w:Work)-[d:DISCUSSES]->(m:Method)
      -[a:ADDRESSES]->(problem:DataProblem {id: 'DataProblem:heterogeneous-source-integration'})
WHERE d.work_id = w.id AND a.work_id = w.id AND d.status = 'stated' AND a.status = 'stated'
OPTIONAL MATCH (w)-[:PUBLISHED_IN]->(v:Venue)
RETURN DISTINCT p.name AS author, w.id AS work_id, w.title AS title, w.year AS year,
       v.name AS venue, m.id AS method_id, m.name AS method, problem.name AS problem,
       a.id AS evidence_id, a.passage_id AS passage_id, a.quote AS evidence, a.provenance AS source_url
ORDER BY work_id, method_id, evidence_id;

// Q6. Which methods explicitly use RDF or GraphQL, and what problems are stated in the same work?
MATCH (w:Work)-[d:DISCUSSES]->(m:Method)-[u:USES]->(t:Technology)
WHERE t.id IN ['Technology:rdf', 'Technology:graphql']
  AND d.work_id = w.id AND u.work_id = w.id AND d.status = 'stated' AND u.status = 'stated'
OPTIONAL MATCH (m)-[a:ADDRESSES]->(p:DataProblem)
WHERE a.work_id = w.id AND a.status = 'stated'
RETURN DISTINCT w.id AS work_id, w.title AS title, m.id AS method_id, m.name AS method,
       t.name AS technology, u.id AS use_id, u.passage_id AS use_passage, u.quote AS use_evidence,
       p.name AS problem, a.id AS problem_evidence_id, a.passage_id AS problem_passage,
       a.quote AS problem_evidence, u.provenance AS source_url
ORDER BY work_id, method_id, technology, use_id, problem_evidence_id;
