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

-- THE CONTAINER RULE, ENFORCED. mealsight/pantry/amounts.py (settle_amounts) is the one definition and every write
-- path goes through it; these triggers are the same rule where a writer that does not (a script, a hand-run SQL
-- statement, a future bug) cannot get past it. SQLite cannot add a CHECK to an existing table, so they are triggers,
-- created idempotently like the index above. A violating INSERT or UPDATE is refused with a 'pantry rule: ...' message
-- (an IntegrityError in Python) and nothing is written. They look at the NEW row only, so rows already stored are
-- never rewritten; a stored row that already broke the rule would be refused on its next UPDATE (the data check,
-- amounts_problems, finds them first). The 0.005000001 is amounts.EMPTY_EPSILON: less than half a grid step is
-- nothing left, and the same tolerance container_count uses.
--   untracked row: package_amount, package_unit and remaining_amount all NULL; quantity above 0, or NULL (unknown)
--   tracked row:   all three set, unit g or ml, size and remaining above 0, quantity = ceil(remaining / size)
-- The pantry name is unique too (pantry_name_unique, created in db/init.py once no name is held twice).
CREATE TRIGGER IF NOT EXISTS pantry_rule_on_insert BEFORE INSERT ON pantry
BEGIN
    SELECT RAISE(ABORT, 'pantry rule: the package size, its unit and what is left are all set or all empty')
    WHERE (NEW.package_amount IS NULL) + (NEW.package_unit IS NULL) + (NEW.remaining_amount IS NULL) NOT IN (0, 3);
    SELECT RAISE(ABORT, 'pantry rule: package_unit is g or ml')
    WHERE NEW.package_unit IS NOT NULL AND NEW.package_unit NOT IN ('g', 'ml');
    SELECT RAISE(ABORT, 'pantry rule: package_amount and remaining_amount are numbers above 0')
    WHERE (NEW.package_amount IS NOT NULL AND (typeof(NEW.package_amount) NOT IN ('integer', 'real') OR NEW.package_amount <= 0)) OR (NEW.remaining_amount IS NOT NULL AND (typeof(NEW.remaining_amount) NOT IN ('integer', 'real') OR NEW.remaining_amount <= 0));
    SELECT RAISE(ABORT, 'pantry rule: sizes_differ is 0, 1 or empty')
    WHERE NEW.sizes_differ IS NOT NULL AND NEW.sizes_differ NOT IN (0, 1);
    SELECT RAISE(ABORT, 'pantry rule: quantity is a number above 0, or empty for unknown')
    WHERE NEW.quantity IS NOT NULL AND (typeof(NEW.quantity) NOT IN ('integer', 'real') OR NEW.quantity <= 0);
    SELECT RAISE(ABORT, 'pantry rule: the quantity of a tracked row is ceil(remaining_amount / package_amount)')
    WHERE NEW.package_amount > 0 AND NEW.remaining_amount > 0 AND (NEW.quantity IS NULL OR NEW.quantity != CAST(NEW.quantity AS INTEGER) OR NOT (NEW.quantity - 1 < (NEW.remaining_amount - 0.005000001) / NEW.package_amount AND (NEW.remaining_amount - 0.005000001) / NEW.package_amount <= NEW.quantity));
    SELECT RAISE(ABORT, 'pantry rule: remaining_amount is at most quantity x package_amount')
    WHERE NEW.remaining_amount > NEW.quantity * NEW.package_amount + 0.005000001;
END;

CREATE TRIGGER IF NOT EXISTS pantry_rule_on_update BEFORE UPDATE ON pantry
BEGIN
    SELECT RAISE(ABORT, 'pantry rule: the package size, its unit and what is left are all set or all empty')
    WHERE (NEW.package_amount IS NULL) + (NEW.package_unit IS NULL) + (NEW.remaining_amount IS NULL) NOT IN (0, 3);
    SELECT RAISE(ABORT, 'pantry rule: package_unit is g or ml')
    WHERE NEW.package_unit IS NOT NULL AND NEW.package_unit NOT IN ('g', 'ml');
    SELECT RAISE(ABORT, 'pantry rule: package_amount and remaining_amount are numbers above 0')
    WHERE (NEW.package_amount IS NOT NULL AND (typeof(NEW.package_amount) NOT IN ('integer', 'real') OR NEW.package_amount <= 0)) OR (NEW.remaining_amount IS NOT NULL AND (typeof(NEW.remaining_amount) NOT IN ('integer', 'real') OR NEW.remaining_amount <= 0));
    SELECT RAISE(ABORT, 'pantry rule: sizes_differ is 0, 1 or empty')
    WHERE NEW.sizes_differ IS NOT NULL AND NEW.sizes_differ NOT IN (0, 1);
    SELECT RAISE(ABORT, 'pantry rule: quantity is a number above 0, or empty for unknown')
    WHERE NEW.quantity IS NOT NULL AND (typeof(NEW.quantity) NOT IN ('integer', 'real') OR NEW.quantity <= 0);
    SELECT RAISE(ABORT, 'pantry rule: the quantity of a tracked row is ceil(remaining_amount / package_amount)')
    WHERE NEW.package_amount > 0 AND NEW.remaining_amount > 0 AND (NEW.quantity IS NULL OR NEW.quantity != CAST(NEW.quantity AS INTEGER) OR NOT (NEW.quantity - 1 < (NEW.remaining_amount - 0.005000001) / NEW.package_amount AND (NEW.remaining_amount - 0.005000001) / NEW.package_amount <= NEW.quantity));
    SELECT RAISE(ABORT, 'pantry rule: remaining_amount is at most quantity x package_amount')
    WHERE NEW.remaining_amount > NEW.quantity * NEW.package_amount + 0.005000001;
END;

-- A grocery list is 'active' (the one the page shows), 'replaced' (retired) or 'recommendation' (a list kept from a
-- recommendation, which does not take the active list's place). Any other word, or none, is refused.
CREATE TRIGGER IF NOT EXISTS grocery_status_on_insert BEFORE INSERT ON grocery_lists
BEGIN
    SELECT RAISE(ABORT, 'grocery rule: status is active, replaced or recommendation')
    WHERE NEW.status IS NULL OR NEW.status NOT IN ('active', 'replaced', 'recommendation');
END;

CREATE TRIGGER IF NOT EXISTS grocery_status_on_update BEFORE UPDATE OF status ON grocery_lists
BEGIN
    SELECT RAISE(ABORT, 'grocery rule: status is active, replaced or recommendation')
    WHERE NEW.status IS NULL OR NEW.status NOT IN ('active', 'replaced', 'recommendation');
END;
