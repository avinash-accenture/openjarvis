-- SHIELD about-me store: ~/.shield/ontology.db (on this Mac only, mode 0600).
-- The words used in "type", "predicate" and "attribute" are defined in
-- vocabulary.toml (the functional sheet). No personal data lives in code.

-- Who and what: people, places, schools, workplaces, shops, pets...
CREATE TABLE IF NOT EXISTS entities (
    id        INTEGER PRIMARY KEY,
    type      TEXT NOT NULL,            -- vocabulary [types]: person, school, place...
    name      TEXT NOT NULL,            -- the main name ("prefLabel")
    is_me     INTEGER NOT NULL DEFAULT 0,  -- exactly one row: you
    notes     TEXT NOT NULL DEFAULT '',
    created   TEXT NOT NULL DEFAULT (datetime('now')),
    updated   TEXT NOT NULL DEFAULT (datetime('now')),
    line      INTEGER NOT NULL DEFAULT 0,      -- where it is in about-me.toml
    added_by  TEXT NOT NULL DEFAULT 'you'      -- you | sam:YYYY-MM-DD (you approved it)
);

-- Other ways to say the same one: nicknames, "my wife", "the school".
CREATE TABLE IF NOT EXISTS aliases (
    id         INTEGER PRIMARY KEY,
    entity_id  INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    alias      TEXT NOT NULL COLLATE NOCASE,   -- "altLabel"
    kind       TEXT NOT NULL DEFAULT 'name',   -- name | nickname | relation
    trusted    INTEGER NOT NULL DEFAULT 1,     -- 0 = suggested, waits for your yes
    source     TEXT NOT NULL DEFAULT 'you',
    UNIQUE (alias, entity_id)
);

-- How they connect: spouse_of, parent_of, attends, works_at, lives_at...
CREATE TABLE IF NOT EXISTS relations (
    id          INTEGER PRIMARY KEY,
    subject_id  INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    predicate   TEXT NOT NULL,                 -- vocabulary [relations]
    object_id   INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    since       TEXT NOT NULL DEFAULT '',
    until       TEXT NOT NULL DEFAULT '',      -- empty = still true
    notes       TEXT NOT NULL DEFAULT '',
    trusted     INTEGER NOT NULL DEFAULT 1,
    source      TEXT NOT NULL DEFAULT 'you',
    line        INTEGER NOT NULL DEFAULT 0,
    added_by    TEXT NOT NULL DEFAULT 'you',
    UNIQUE (subject_id, predicate, object_id)
);

-- Facts about one of them: role, birthday, bus pickup, school hours...
CREATE TABLE IF NOT EXISTS facts (
    id          INTEGER PRIMARY KEY,
    entity_id   INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    attribute   TEXT NOT NULL,                 -- vocabulary [attributes]
    value       TEXT NOT NULL DEFAULT '',      -- "Grade 2", "Nurse"...
    at_time     TEXT NOT NULL DEFAULT '',      -- "07:42" (24 h)
    days        TEXT NOT NULL DEFAULT '',      -- "Mon-Fri", "Sat", "" = every day
    place_id    INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    valid_from  TEXT NOT NULL DEFAULT '',      -- e.g. the school year
    valid_to    TEXT NOT NULL DEFAULT '',
    trusted     INTEGER NOT NULL DEFAULT 1,
    source      TEXT NOT NULL DEFAULT 'you',
    updated     TEXT NOT NULL DEFAULT (datetime('now')),
    line        INTEGER NOT NULL DEFAULT 0,
    added_by    TEXT NOT NULL DEFAULT 'you'
);

-- What needs taking care of, by whom, for whom, and when.
CREATE TABLE IF NOT EXISTS responsibilities (
    id         INTEGER PRIMARY KEY,
    title      TEXT NOT NULL,                  -- "School bus drop-off"
    owner_id   INTEGER REFERENCES entities(id) ON DELETE SET NULL,  -- who handles it
    for_id     INTEGER REFERENCES entities(id) ON DELETE SET NULL,  -- who it's for
    area       TEXT NOT NULL DEFAULT '',       -- vocabulary [areas]: school, health...
    cadence    TEXT NOT NULL DEFAULT 'once',   -- once | daily | weekdays | weekly | monthly | yearly
    days       TEXT NOT NULL DEFAULT '',
    at_time    TEXT NOT NULL DEFAULT '',
    due        TEXT NOT NULL DEFAULT '',       -- date, for "once" and yearly items
    importance TEXT NOT NULL DEFAULT 'normal', -- critical | high | normal | low
    status     TEXT NOT NULL DEFAULT 'active', -- active | paused | done
    notes      TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT 'you',
    place_id   INTEGER REFERENCES entities(id) ON DELETE SET NULL,  -- where it happens
    line       INTEGER NOT NULL DEFAULT 0,
    added_by   TEXT NOT NULL DEFAULT 'you'
);

CREATE INDEX IF NOT EXISTS aliases_by_alias ON aliases(alias);
CREATE INDEX IF NOT EXISTS facts_by_entity ON facts(entity_id, attribute);
CREATE INDEX IF NOT EXISTS relations_by_subject ON relations(subject_id, predicate);
