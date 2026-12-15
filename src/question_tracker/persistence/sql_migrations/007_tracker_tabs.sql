CREATE TABLE tracker_tabs (
    year_key TEXT NOT NULL,
    module_key TEXT NOT NULL,
    tab_id TEXT NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    position INTEGER NOT NULL,
    boxes INTEGER NOT NULL CHECK (boxes > 0),
    accepts_sheets INTEGER NOT NULL,
    accepts_papers INTEGER NOT NULL,
    PRIMARY KEY (year_key, module_key, tab_id),
    UNIQUE (year_key, module_key, position)
);

CREATE TABLE tracker_tab_sheets (
    year_key TEXT NOT NULL,
    module_key TEXT NOT NULL,
    question_set_id TEXT NOT NULL REFERENCES question_sets(id) ON DELETE CASCADE,
    tab_id TEXT NOT NULL,
    PRIMARY KEY (year_key, module_key, question_set_id),
    FOREIGN KEY (year_key, module_key, tab_id)
        REFERENCES tracker_tabs(year_key, module_key, tab_id) ON DELETE CASCADE
);
