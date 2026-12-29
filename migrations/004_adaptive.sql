CREATE TABLE memories (
id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, sensitive INTEGER NOT NULL,
payload TEXT NOT NULL CHECK(json_valid(payload)),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE TABLE reflections (
id TEXT PRIMARY KEY NOT NULL, topic TEXT NOT NULL, signal TEXT NOT NULL,
payload TEXT NOT NULL CHECK(json_valid(payload)),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE TABLE guidance_usage (
id TEXT PRIMARY KEY NOT NULL, operation_id TEXT NOT NULL UNIQUE REFERENCES operations(id),
payload TEXT NOT NULL CHECK(json_valid(payload)),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE INDEX reflection_history ON reflections(topic,created_at);
CREATE TABLE operation_changes_v4 (operation_id TEXT NOT NULL REFERENCES operations(id),
sequence_no INTEGER NOT NULL CHECK(sequence_no>0),
entity_type TEXT NOT NULL CHECK(entity_type IN ('rooms','items','purchase_records','item_events','consumption_rules','routine_flows','routine_stages','behavior_rules','growth_goals','growth_revisions','growth_days','growth_evidence','growth_reviews','growth_prompts','memories','reflections','guidance_usage')),
entity_id TEXT NOT NULL,
change_kind TEXT NOT NULL CHECK(change_kind IN ('insert','update')),
before_json TEXT CHECK(before_json IS NULL OR json_valid(before_json)),
after_json TEXT NOT NULL CHECK(json_valid(after_json)),
expected_version INTEGER NOT NULL CHECK(expected_version>0),
PRIMARY KEY(operation_id,sequence_no),
UNIQUE(operation_id,entity_type,entity_id),
CHECK((change_kind='insert' AND before_json IS NULL) OR (change_kind='update' AND before_json IS NOT NULL))) STRICT;

INSERT INTO operation_changes_v4 SELECT * FROM operation_changes;
DROP TABLE operation_changes;
ALTER TABLE operation_changes_v4 RENAME TO operation_changes;
CREATE INDEX changes_entity ON operation_changes(entity_type,entity_id);
