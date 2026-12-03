CREATE TABLE actions(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    device TEXT NOT NULL,
    action TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user');
CREATE TABLE board_digests(
    id INTEGER PRIMARY KEY,
    meeting TEXT NOT NULL,             -- YYYY-MM-DD
    kind TEXT NOT NULL DEFAULT 'minutes',
    title TEXT NOT NULL DEFAULT '',
    digest TEXT NOT NULL,              -- JSON from the model, cleaned
    source_hash TEXT NOT NULL,
    source_chars INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE body_log(
    date TEXT PRIMARY KEY,
    weight_lb REAL NOT NULL, fat_pct REAL, muscle_lb REAL,
    source TEXT, updated_at REAL
);
CREATE TABLE call_notes(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    who TEXT NOT NULL DEFAULT '',
    mission TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL,
    actions TEXT NOT NULL DEFAULT '[]',
    body TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE campaign_money(
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL, cents INTEGER NOT NULL,
  who TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);
CREATE TABLE captains_log(
    day TEXT PRIMARY KEY,
    lines TEXT NOT NULL DEFAULT '[]',
    missions TEXT NOT NULL DEFAULT '{}',
    text TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE client_forms(client_id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL);
CREATE TABLE client_report_words(
    client_id INTEGER NOT NULL,
    name TEXT NOT NULL,      -- ids can be reused after a removal: words follow the person, not the number
    month TEXT NOT NULL,     -- YYYY-MM
    words TEXT NOT NULL,
    PRIMARY KEY(client_id, name, month)
);
CREATE TABLE clients(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'lead',
    goal TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',      -- became a paying client
    next_touch TEXT NOT NULL DEFAULT '',      -- date of the next touchpoint
    next_what TEXT NOT NULL DEFAULT '',       -- what it is ("week 4 check-in")
    last_touch TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '[]',         -- JSON list of {day, text}
    history TEXT NOT NULL DEFAULT '[]',       -- JSON list of {day, stage}
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE decisions(
    id INTEGER PRIMARY KEY,
    what TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '',
    topic TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL,
    session TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE episodes(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    session TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE food_log(
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL, time TEXT NOT NULL DEFAULT '', item TEXT NOT NULL,
    calories REAL, protein_g REAL, carbs_g REAL, fat_g REAL,
    UNIQUE(date, time, item)
);
CREATE TABLE forum_drills(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    question TEXT NOT NULL,
    issue TEXT NOT NULL DEFAULT '',
    answer TEXT NOT NULL,
    words INTEGER NOT NULL,
    seconds REAL NOT NULL,
    timed INTEGER NOT NULL DEFAULT 0,     -- 1 = a real stopwatch, 0 = estimated from the words
    fillers INTEGER NOT NULL DEFAULT 0,
    hedges INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE garmin_activities(
    activity_id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    start TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    type_key TEXT NOT NULL DEFAULT '',
    duration_min REAL,
    started_at REAL,
    first_seen REAL NOT NULL,
    summary_key TEXT NOT NULL DEFAULT '',     -- Garmin's list summary (sets, reps, categories): it moves when details land
    summary_active INTEGER NOT NULL DEFAULT 0,
    sets_key TEXT NOT NULL DEFAULT '',        -- the last set list pulled, to tell when two pulls agree
    sets_total INTEGER NOT NULL DEFAULT 0,
    sets_active INTEGER NOT NULL DEFAULT 0,
    sets_real INTEGER NOT NULL DEFAULT 0,
    sets_unlabeled INTEGER NOT NULL DEFAULT 0,
    imported_at REAL,
    settle_until REAL NOT NULL DEFAULT 0,     -- re-check every 2 min until then (a new activity's details post late)
    same_checks INTEGER NOT NULL DEFAULT 0,
    notified_at REAL
);
CREATE TABLE garmin_sets(
    activity_id INTEGER NOT NULL,
    set_order INTEGER NOT NULL,
    kind TEXT NOT NULL,                       -- active | rest
    category TEXT NOT NULL DEFAULT '',        -- Garmin's best guess: PUSH_UP, UNKNOWN, ...
    garmin_name TEXT NOT NULL DEFAULT '',     -- and its variant, when it gave one (AIR_SQUAT)
    exercise TEXT NOT NULL DEFAULT '',        -- what the lift log calls it ('' for rest)
    reps INTEGER,
    weight_lb REAL,
    duration_s REAL,
    started_at REAL,
    PRIMARY KEY(activity_id, set_order)
);
CREATE TABLE gate_log(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    event TEXT NOT NULL,
    action_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    session TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '');
CREATE TABLE glossary(
  term TEXT PRIMARY KEY,
  meaning TEXT DEFAULT '',
  say TEXT DEFAULT '',
  status TEXT DEFAULT 'known',      -- known | asked | skipped
  seen_in TEXT DEFAULT '',
  created_at REAL,
  updated_at REAL
);
CREATE TABLE gym_sessions(
    id INTEGER PRIMARY KEY,
    client TEXT NOT NULL,
    event_id TEXT,
    event_title TEXT,
    scheduled_start REAL,
    scheduled_end REAL,
    started_at REAL NOT NULL,
    ended_at REAL,
    last_motion REAL,
    status TEXT NOT NULL DEFAULT 'active',   -- active | completed
    end_reason TEXT,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE habit_log(
    key TEXT NOT NULL, day TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(key, day));
CREATE TABLE habits(
    key TEXT PRIMARY KEY, name TEXT NOT NULL, icon TEXT NOT NULL DEFAULT 'spark',
    private INTEGER NOT NULL DEFAULT 0, position INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL);
CREATE TABLE health_daily(
    date TEXT PRIMARY KEY,
    sleep_hours REAL, sleep_score REAL, resting_hr REAL, hrv REAL,
    steps INTEGER, body_battery REAL, stress REAL,
    source TEXT, updated_at REAL
);
CREATE TABLE inbox_items(
    msg_id TEXT PRIMARY KEY, thread_id TEXT, sender TEXT, subject TEXT, snippet TEXT, received TEXT,
    source TEXT, status TEXT NOT NULL DEFAULT 'new', kind TEXT DEFAULT '', summary TEXT DEFAULT '',
    proposals TEXT DEFAULT '[]', created_at REAL, updated_at REAL);
CREATE TABLE indicator_log(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    mission TEXT NOT NULL,
    name TEXT NOT NULL,
    n INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
CREATE TABLE insights(
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    memory_id INTEGER,
    confidence REAL NOT NULL DEFAULT 0,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    params TEXT NOT NULL DEFAULT '{}',
    evidence TEXT NOT NULL DEFAULT '',
    forgotten INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE kpi_history (
    day TEXT NOT NULL,
    key TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY (day, key)
);
CREATE TABLE lessons(
    id INTEGER PRIMARY KEY,
    situation TEXT NOT NULL,
    worked TEXT NOT NULL DEFAULT '',
    didnt TEXT NOT NULL DEFAULT '',
    mission TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE lift_sets(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    exercise TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 0,
    reps INTEGER NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE memories(
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,              -- fact | preference | routine | episode_summary | note
    content TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    importance REAL NOT NULL DEFAULT 0.5,
    source TEXT NOT NULL DEFAULT 'user',
    key TEXT UNIQUE,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    embedding BLOB);
CREATE TABLE mindmap_edges(
    id INTEGER PRIMARY KEY,
    src INTEGER NOT NULL REFERENCES mindmap_nodes(id) ON DELETE CASCADE,
    dst INTEGER NOT NULL REFERENCES mindmap_nodes(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'related',
    created_at REAL NOT NULL,
    UNIQUE(src, dst, kind)
);
CREATE TABLE mindmap_nodes(
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    parent_id INTEGER REFERENCES mindmap_nodes(id) ON DELETE CASCADE,
    level INTEGER NOT NULL DEFAULT 0,
    branch TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'user',
    source_ref TEXT,
    provenance TEXT NOT NULL DEFAULT 'stated',
    status TEXT NOT NULL DEFAULT 'active',
    notes TEXT NOT NULL DEFAULT '',
    due TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_verified TEXT NOT NULL DEFAULT '');
CREATE TABLE notice_feedback(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    notification_id INTEGER,
    kind TEXT NOT NULL,
    outcome TEXT NOT NULL            -- acted | dismissed
);
CREATE TABLE notifications(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    spoken INTEGER NOT NULL DEFAULT 0,
    held_for_quiet INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE open_loops(
    id INTEGER PRIMARY KEY,
    what TEXT NOT NULL,
    who TEXT NOT NULL DEFAULT '',
    direction TEXT NOT NULL DEFAULT 'i_owe',  -- i_owe | owed_to_me
    due TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',      -- open | closed | dropped
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    closed_at REAL
);
CREATE TABLE packages(
    id TEXT PRIMARY KEY, key TEXT UNIQUE, item TEXT, extra INTEGER DEFAULT 0, sender TEXT, status TEXT,
    expected TEXT, expected_end TEXT, order_id TEXT, tracking TEXT, delivered_on TEXT, last_mail TEXT,
    last_sent TEXT, first_seen TEXT, dismissed INTEGER DEFAULT 0);
CREATE TABLE pain_log(
    day TEXT NOT NULL,
    area TEXT NOT NULL,
    rating INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    PRIMARY KEY(day, area)
);
CREATE TABLE pain_tags(
    day TEXT NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY(day, tag)
);
CREATE TABLE people(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    relation TEXT NOT NULL DEFAULT '',
    birthday TEXT NOT NULL DEFAULT '',         -- MM-DD, no year
    notes TEXT NOT NULL DEFAULT '',
    touch_days INTEGER NOT NULL DEFAULT 0,      -- 0 = no stay-in-touch nudges (the default)
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE person_notes(
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL,
    kind TEXT NOT NULL,                         -- gift | note | talked | moment (day = when)
    text TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,            -- a gift idea already given
    created_at REAL NOT NULL
);
CREATE TABLE reading(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    mission TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE referral_asks(
    client_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    day TEXT NOT NULL,
    PRIMARY KEY(client_id, name)
);
CREATE TABLE reminders(
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'reminder', -- reminder | timer
    text TEXT NOT NULL,
    due_at REAL NOT NULL,
    repeat TEXT NOT NULL DEFAULT '',      -- '' | daily | weekdays | weekly
    room TEXT,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | fired | cancelled
    created_at REAL NOT NULL,
    fired_at REAL
);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE staff (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    title TEXT NOT NULL,
    emoji TEXT NOT NULL DEFAULT '',
    brief TEXT NOT NULL,
    voice TEXT NOT NULL DEFAULT '',
    tools TEXT NOT NULL DEFAULT '[]',
    effort TEXT NOT NULL DEFAULT 'low',
    standing TEXT NOT NULL DEFAULT '',
    hired_by TEXT NOT NULL DEFAULT 'basil',
    hired_at REAL NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE staff_work (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee TEXT NOT NULL,
    task TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'task',
    status TEXT NOT NULL,
    report TEXT NOT NULL DEFAULT '',
    steps TEXT NOT NULL DEFAULT '[]',
    assigned_by TEXT NOT NULL DEFAULT 'basil',
    started_at REAL NOT NULL,
    finished_at REAL,
    cost_usd REAL NOT NULL DEFAULT 0,
    response TEXT NOT NULL DEFAULT ''
);
CREATE TABLE supporters(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    helps TEXT NOT NULL DEFAULT '',        -- comma list from HELPS
    contact TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'offered',
    note TEXT NOT NULL DEFAULT '',
    offered_on TEXT NOT NULL,
    last_contact TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE tasks(
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'working',   -- working | waiting_on_you | blocked | done
    note TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL DEFAULT '',
    default_answer TEXT NOT NULL DEFAULT '',
    blocked_reason TEXT NOT NULL DEFAULT '',
    next_action TEXT NOT NULL DEFAULT '',
    due TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    done_at REAL
);
CREATE TABLE terms(
    name TEXT PRIMARY KEY COLLATE NOCASE,
    start TEXT NOT NULL,
    certified TEXT NOT NULL DEFAULT '',   -- why it counts: "you said so" or "email from va.gov, Dec 3"
    books INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE testimonials(
    client_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    words TEXT NOT NULL DEFAULT '',
    permission TEXT NOT NULL DEFAULT 'unclear',
    day TEXT NOT NULL,
    PRIMARY KEY(client_id, name)
);
CREATE TABLE trial_leads(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    start TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    checkin_done TEXT NOT NULL DEFAULT '',
    convo_done TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT '',       -- '' open | joined | passed
    created_at REAL NOT NULL
);
CREATE TABLE undo_journal(
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,                 -- house | reminder_cancel | reminder_restore | loop_reopen | loop_drop | blocked
    label TEXT NOT NULL,
    inverse TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'  -- pending | undone | failed
);
CREATE TABLE va_items(
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                 -- vre | claim | appeal | appointment | note
    title TEXT NOT NULL,
    on_date TEXT NOT NULL DEFAULT '',   -- due date (task) or appointment / event date
    status TEXT NOT NULL DEFAULT 'open',
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'owner', -- owner | email
    ref TEXT NOT NULL DEFAULT '',       -- mail id for email entries (dedupe)
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE voter_talks(
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    who TEXT NOT NULL DEFAULT '',
    place TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL,
    issues TEXT NOT NULL DEFAULT '',       -- comma list from ISSUES
    follow_up INTEGER NOT NULL DEFAULT 0,  -- 1 = the user owes them a call back, 2 = done
    followed_up_on TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE workouts(
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL, start TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
    duration_min REAL, avg_hr REAL, calories REAL, source TEXT,
    UNIQUE(date, start, kind)
);
CREATE INDEX gate_log_ts ON gate_log(ts);
CREATE INDEX idx_episodes_ts ON episodes(ts);
CREATE INDEX idx_memories_kind ON memories(kind);
CREATE INDEX idx_person_notes ON person_notes(person_id, kind);
CREATE INDEX inbox_items_status ON inbox_items(status);
CREATE INDEX lift_sets_ex ON lift_sets(exercise, day);
CREATE INDEX mindmap_parent ON mindmap_nodes(parent_id);
CREATE UNIQUE INDEX mindmap_ref ON mindmap_nodes(source_ref) WHERE source_ref IS NOT NULL;
CREATE INDEX staff_work_by_employee ON staff_work(employee, started_at);
