-- One weekly shared request-attempt budget for all PDFTR Free users.
-- week_start is UTC ISO timestamp for Monday 00:00 Asia/Tokyo.
CREATE TABLE IF NOT EXISTS free_gateway_weekly_requests (
    week_start TEXT PRIMARY KEY,
    used INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
