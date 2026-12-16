CREATE TABLE credit_ledger(
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    cap INTEGER NOT NULL CHECK(cap >= 0),
    state TEXT NOT NULL CHECK(state IN ('reserved', 'unknown', 'released', 'settled')),
    quoted INTEGER CHECK(quoted >= 0),
    reported INTEGER CHECK(reported >= 0),
    charged INTEGER CHECK(charged >= 0),
    settlement_note TEXT,
    settled_at REAL,
    updated REAL NOT NULL,
    CHECK ((state = 'settled' AND charged IS NOT NULL AND settled_at IS NOT NULL)
        OR (state != 'settled' AND charged IS NULL AND settled_at IS NULL))
)
