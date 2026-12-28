CREATE TABLE growth_goals (
id TEXT PRIMARY KEY NOT NULL,
day TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('active','paused','ended')), direction TEXT NOT NULL,
payload TEXT NOT NULL CHECK(json_valid(payload) AND json_type(payload)='object'),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE TABLE growth_revisions (
id TEXT PRIMARY KEY NOT NULL, goal_id TEXT NOT NULL REFERENCES growth_goals(id),
day TEXT NOT NULL, seq INTEGER NOT NULL, state TEXT NOT NULL,
payload TEXT NOT NULL CHECK(json_valid(payload) AND json_type(payload)='object'),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE TABLE growth_days (
id TEXT PRIMARY KEY NOT NULL, goal_id TEXT NOT NULL REFERENCES growth_goals(id),
day TEXT NOT NULL, revision_id TEXT NOT NULL REFERENCES growth_revisions(id),
payload TEXT NOT NULL CHECK(json_valid(payload) AND json_type(payload)='object'),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE TABLE growth_evidence (
id TEXT PRIMARY KEY NOT NULL, goal_id TEXT NOT NULL REFERENCES growth_goals(id),
day TEXT NOT NULL, day_id TEXT NOT NULL REFERENCES growth_days(id),
payload TEXT NOT NULL CHECK(json_valid(payload) AND json_type(payload)='object'),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE TABLE growth_reviews (
id TEXT PRIMARY KEY NOT NULL, goal_id TEXT NOT NULL REFERENCES growth_goals(id),
day TEXT NOT NULL, start_day TEXT NOT NULL, end_day TEXT NOT NULL,
payload TEXT NOT NULL CHECK(json_valid(payload) AND json_type(payload)='object'),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE TABLE growth_prompts (
id TEXT PRIMARY KEY NOT NULL, goal_id TEXT NOT NULL REFERENCES growth_goals(id),
day TEXT NOT NULL, kind TEXT NOT NULL,
payload TEXT NOT NULL CHECK(json_valid(payload) AND json_type(payload)='object'),
created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
version INTEGER NOT NULL CHECK(version>0),
is_void INTEGER NOT NULL CHECK(is_void IN (0,1))) STRICT;
CREATE UNIQUE INDEX growth_current ON growth_goals((1)) WHERE is_void=0 AND state IN ('active','paused');
CREATE UNIQUE INDEX growth_history ON growth_revisions(goal_id,seq) WHERE is_void=0;
CREATE UNIQUE INDEX growth_daily ON growth_days(goal_id,day) WHERE is_void=0;
CREATE UNIQUE INDEX growth_reminder ON growth_prompts(goal_id,kind,day) WHERE is_void=0;
CREATE INDEX growth_sources ON growth_evidence(day_id);
CREATE INDEX growth_reports ON growth_reviews(goal_id,day);
CREATE TABLE operation_changes_v3 (operation_id TEXT NOT NULL REFERENCES operations(id),
sequence_no INTEGER NOT NULL CHECK(sequence_no>0),
entity_type TEXT NOT NULL CHECK(entity_type IN ('rooms','items','purchase_records','item_events','consumption_rules','routine_flows','routine_stages','behavior_rules','growth_goals','growth_revisions','growth_days','growth_evidence','growth_reviews','growth_prompts')),
entity_id TEXT NOT NULL,
change_kind TEXT NOT NULL CHECK(change_kind IN ('insert','update')),
before_json TEXT CHECK(before_json IS NULL OR json_valid(before_json)),
after_json TEXT NOT NULL CHECK(json_valid(after_json)),
expected_version INTEGER NOT NULL CHECK(expected_version>0),
PRIMARY KEY(operation_id,sequence_no),
UNIQUE(operation_id,entity_type,entity_id),
CHECK((change_kind='insert' AND before_json IS NULL) OR (change_kind='update' AND before_json IS NOT NULL))) STRICT;

INSERT INTO operation_changes_v3 SELECT * FROM operation_changes;
DROP TABLE operation_changes;
ALTER TABLE operation_changes_v3 RENAME TO operation_changes;
CREATE INDEX changes_entity ON operation_changes(entity_type,entity_id);
