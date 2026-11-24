-- Preserve Free translation jobs and let the existing agent poll claim them after quota resets.
-- This migration is additive and intentionally not auto-deployed.
ALTER TABLE jobs ADD COLUMN deferred_until DATETIME;
ALTER TABLE jobs ADD COLUMN defer_count INTEGER NOT NULL DEFAULT 0 CHECK (defer_count >= 0);
CREATE INDEX IF NOT EXISTS idx_jobs_deferred_until ON jobs(status, deferred_until);
