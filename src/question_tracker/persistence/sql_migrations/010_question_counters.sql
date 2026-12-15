CREATE TABLE question_counters (
    question_set_id TEXT NOT NULL REFERENCES question_sets(id) ON DELETE CASCADE,
    level INTEGER NOT NULL CHECK (level BETWEEN 0 AND 2),
    kind TEXT NOT NULL CHECK (kind IN ('numbers','letters','LETTERS','roman','ROMAN','custom')),
    custom_values TEXT NOT NULL,
    PRIMARY KEY (question_set_id, level)
);
