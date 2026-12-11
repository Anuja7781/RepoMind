CREATE KEYSPACE app
WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 3};

CREATE TABLE app.events (
    tenant_id UUID,
    event_id UUID,
    payload TEXT,
    PRIMARY KEY ((tenant_id), event_id)
);
