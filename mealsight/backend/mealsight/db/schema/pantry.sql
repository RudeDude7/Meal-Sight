-- pantry.db schema.
--
-- Tracks what MealSight currently believes is in the user's fridge and
-- pantry, mostly derived from photo analysis. Owned entirely by the
-- pantry MCP server — no foreign keys to recipes.db or
-- user_intelligence.db, since those are separate physical database files
-- and SQLite cannot join across them anyway. Cross-database data flow is
-- the agent's job, not SQL's.

CREATE TABLE IF NOT EXISTS pantry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    quantity REAL,
    unit TEXT,
    category TEXT NOT NULL,
    -- The CONDITION a photo observed ('fresh', 'wilted', ...), not an expiry: it stays 'fresh' for food that expired
    -- weeks ago. Expiry is estimated_shelf_days / expiry_date, read as days_remaining. (Would be vision_condition.)
    freshness_status TEXT DEFAULT 'fresh',
    estimated_shelf_days INTEGER,
    added_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_seen_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    source TEXT DEFAULT 'photo',
    -- Expiry. 'estimated' (the default) means expiry is added_date + estimated_shelf_days, a guess from a table.
    -- 'printed' means the user typed the date on the packaging into expiry_date. 'derived' means the user gave a
    -- manufactured_date and a duration (duration_value + duration_unit) and expiry_date was computed from them.
    -- expiry_date is only meaningful for the last two; see mealsight/pantry/expiry.py.
    expiry_date TEXT,
    expiry_source TEXT NOT NULL DEFAULT 'estimated',
    manufactured_date TEXT,
    duration_value INTEGER,
    duration_unit TEXT,
    -- What vision actually wrote for this row, kept even when the displayed name is cleaned or corrected.
    -- vision_uncertain is 1 when that text was hedged ("meat likely pork"); see utils/vision_uncertainty.py.
    vision_text TEXT,
    vision_confidence TEXT,
    vision_uncertain INTEGER NOT NULL DEFAULT 0,
    -- An optional real amount for a packaged item ("1 jar, 450 g"). All three are NULL for an item with no
    -- amount, which behaves exactly as before. `quantity` and `unit` keep their old meaning (how many containers,
    -- and of what); these add the amount inside them. package_amount is the size of ONE container, in
    -- package_unit ('g' or 'ml'); remaining_amount is what is left across ALL containers, in the same unit.
    -- While tracked, quantity is always ceil(remaining_amount / package_amount): the container count only
    -- drops when a container is used up. See mealsight/pantry/amounts.py.
    package_amount REAL,
    package_unit TEXT,
    remaining_amount REAL,
    -- 1 when the containers on this row were NOT all the same size (a 500 g bag added beside a 1 kg one): package_amount
    -- is then an average and quantity a count worked out from it, neither of which names a real container, so the
    -- page shows only what is left. NULL or 0 means the sizes do not differ. Set when a container of a different
    -- size is added (pantry.capture._add_package); cleared when the user states a size (edit or Replace) or the
    -- row stops being tracked or is used up. MIGRATION NOTE: a row built from mixed sizes BEFORE this column existed
    -- reads as "sizes do not differ" and cannot be told apart from a true one; that is accepted (every real row at
    -- the time held one container).
    sizes_differ INTEGER,
    -- The name exactly as the user typed it, shown instead of `name` when set. `name` is the MATCH KEY (the
    -- normalised, canonical form every lookup uses: "Sweet Potatoes" is stored as "sweet potato"). NULL means the
    -- typed name is the key itself, or the row came from a photo.
    display_name TEXT
);

-- Per-installation corrections: "when vision writes THIS hedged phrase, the user meant THAT". Applied when a
-- photo is read (mealsight/pantry/aliases.py), never to recipe matching, and never written into recipes.db.
CREATE TABLE IF NOT EXISTS pantry_aliases (
    vision_key TEXT PRIMARY KEY,
    vision_text TEXT NOT NULL,
    name TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pantry_alias_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vision_key TEXT NOT NULL,
    name TEXT,
    action TEXT NOT NULL,
    changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS shelf_life_reference (
    item_name TEXT PRIMARY KEY,
    category TEXT,
    shelf_days_refrigerated INTEGER,
    shelf_days_frozen INTEGER,
    shelf_days_pantry INTEGER
);

CREATE TABLE IF NOT EXISTS grocery_lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status TEXT DEFAULT 'active',
    estimated_total_cost REAL,
    items TEXT NOT NULL,
    plan TEXT
);

-- At most ONE list is active: the one the Grocery page shows. A partial unique index makes a second active row
-- impossible (every active row has the same key), so the invariant does not depend on every writer remembering to
-- retire the old list first. A database that already holds more than one is repaired before this runs (the newest
-- stays active, the rest become 'replaced'): see db/init.py.
CREATE UNIQUE INDEX IF NOT EXISTS one_active_grocery_list ON grocery_lists(status) WHERE status = 'active';

-- Grocery suggestions the user said "not now" to. A row lasts while the pantry item still qualifies (still low, still
-- near its expiry): once it no longer does (restocked, used up, thrown out) the row is dropped, so the NEXT time it
-- qualifies it can be offered again. See mealsight.pantry.grocery_suggest.
CREATE TABLE IF NOT EXISTS grocery_dismissed (
    name TEXT PRIMARY KEY,
    dismissed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- The recommendation the user is working toward: at most one row (id 1), shared like the grocery list it feeds.
-- See mealsight.pantry.grocery_kept.
CREATE TABLE IF NOT EXISTS kept_recommendation (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    session_id TEXT NOT NULL,
    recipe_id TEXT NOT NULL,
    recipe_name TEXT NOT NULL,
    servings INTEGER,
    kept_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    item_names TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS consumption_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_name TEXT NOT NULL,
    quantity_used REAL,
    used_for_recipe TEXT,
    -- NULL: quantity_used counts containers/items (the original meaning). 'g' or 'ml': it is an amount drawn
    -- from a packaged item's remaining_amount.
    unit TEXT,
    consumed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- waste_log: every logged instance of food thrown out, with a reason —
-- separate from consumption_log (which records ANY quantity decrease,
-- waste included, with no reason attached) because this table exists
-- specifically to support reason-aware insights (mealsight.pantry.waste).
-- estimated_cost has no price data anywhere in this project — the
-- column exists per spec, but nothing ever writes a non-null value into
-- it; see mealsight.pantry.waste's own module docstring.
CREATE TABLE IF NOT EXISTS waste_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_name TEXT NOT NULL,
    quantity_wasted REAL,
    unit TEXT,
    reason TEXT NOT NULL,
    estimated_cost REAL,
    logged_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_pantry_category ON pantry(category);
CREATE INDEX IF NOT EXISTS idx_pantry_name ON pantry(name);
CREATE INDEX IF NOT EXISTS idx_pantry_last_seen_date ON pantry(last_seen_date);
CREATE INDEX IF NOT EXISTS idx_waste_log_item_name ON waste_log(item_name);
CREATE INDEX IF NOT EXISTS idx_waste_log_logged_at ON waste_log(logged_at);
