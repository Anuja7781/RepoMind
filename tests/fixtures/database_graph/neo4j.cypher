MATCH (person:Person)-[:KNOWS]->(friend:Person)
RETURN person, friend;

CREATE CONSTRAINT person_id IF NOT EXISTS
FOR (person:Person) REQUIRE person.id IS UNIQUE;
