-- CyberGuard database schema (PostgreSQL).
-- Applied by database/init_db.py. Every statement uses IF NOT EXISTS, so running it again is safe.
-- The full uploaded file is never stored here (FR-16).

-- One row per uploaded log file. Holds the upload details and summary counts.
CREATE TABLE IF NOT EXISTS analyses (
    id                BIGSERIAL PRIMARY KEY,
    original_filename TEXT NOT NULL,
    file_size_bytes   INTEGER NOT NULL CHECK (file_size_bytes >= 0),
    status            TEXT NOT NULL DEFAULT 'uploaded'
                      CHECK (status IN ('uploaded', 'parsing', 'completed', 'failed')),
    total_lines       INTEGER NOT NULL DEFAULT 0 CHECK (total_lines >= 0),
    skipped_lines     INTEGER NOT NULL DEFAULT 0 CHECK (skipped_lines >= 0),
    event_count       INTEGER NOT NULL DEFAULT 0 CHECK (event_count >= 0),
    error_message     TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at      TIMESTAMPTZ
);

-- One row per parsed log line that produced an event. Stores parsed fields, not the raw line.
CREATE TABLE IF NOT EXISTS parsed_events (
    id            BIGSERIAL PRIMARY KEY,
    analysis_id   BIGINT NOT NULL REFERENCES analyses (id) ON DELETE CASCADE,
    line_number   INTEGER NOT NULL CHECK (line_number > 0),
    occurred_at   TIMESTAMPTZ,
    log_level     TEXT,                 -- severity from the log line (FR-05), if present
    event_type    TEXT NOT NULL,        -- for example login_failure, login_success, app_error, http_request
    outcome       TEXT CHECK (outcome IN ('success', 'failure', 'other')),
    username      TEXT,                 -- stored locally only; never sent to Gemini (CLAUDE.md)
    source_ip     TEXT,
    endpoint      TEXT,                 -- web server lines only (FR-06c)
    http_method   TEXT,                 -- web server lines only (FR-05)
    http_status   INTEGER CHECK (http_status BETWEEN 100 AND 599),
    component     TEXT,                 -- application log lines only, e.g. "payment"
    message       TEXT,                 -- extracted message text, never the whole raw line
    is_suspicious BOOLEAN NOT NULL DEFAULT FALSE  -- set by detection rules (FR-07)
);

-- Upgrade path for databases created before Phase 4 (CREATE TABLE above is skipped then).
ALTER TABLE parsed_events ADD COLUMN IF NOT EXISTS http_method TEXT;
ALTER TABLE parsed_events ADD COLUMN IF NOT EXISTS component TEXT;

-- One row per detected incident (FR-07, FR-08). Types are the four from decision D-09.
CREATE TABLE IF NOT EXISTS incidents (
    id            BIGSERIAL PRIMARY KEY,
    analysis_id   BIGINT NOT NULL REFERENCES analyses (id) ON DELETE CASCADE,
    incident_type TEXT NOT NULL
                  CHECK (incident_type IN ('FAILED_LOGIN_BURST', 'LOGIN_SUCCESS_AFTER_FAILURES',
                                           'REPEATED_APP_ERROR', 'REPEATED_SERVER_ERROR')),
    severity      TEXT NOT NULL CHECK (severity IN ('Low', 'Medium', 'High', 'Critical')),
    status        TEXT NOT NULL DEFAULT 'Open'
                  CHECK (status IN ('Open', 'Investigating', 'Resolved')),
    title         TEXT NOT NULL,
    source_ip     TEXT,
    endpoint      TEXT,                 -- normalized endpoint, e.g. /api/orders/{id} (FR-06c)
    component     TEXT,                 -- application component (FR-06b)
    normalized_message TEXT,            -- normalized error text, no usernames or IPs (FR-06b)
    event_count   INTEGER NOT NULL CHECK (event_count > 0),  -- peak occurrences in one window
    window_start  TIMESTAMPTZ,          -- first event time in the burst
    window_end    TIMESTAMPTZ,          -- last event time in the burst
    evidence      TEXT NOT NULL,        -- JSON summary: rule, count, window, IP/endpoint/error (no usernames)
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),  -- detection time (FR-08)
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()   -- last status change (FR-11)
);

-- Upgrade path for databases created before Phase 5.
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS component TEXT;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS normalized_message TEXT;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

-- Evidence links (FR-08): every event that belongs to an incident.
CREATE TABLE IF NOT EXISTS incident_events (
    incident_id BIGINT NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    event_id    BIGINT NOT NULL REFERENCES parsed_events (id) ON DELETE CASCADE,
    PRIMARY KEY (incident_id, event_id)
);

-- Gemini outputs (FR-18, FR-19). Each row is either an incident explanation or an analysis summary.
-- status: 'success' = validated Gemini text; 'fallback' = Gemini failed or its answer broke the
-- output rules, so a rule-based text was stored instead (FR-21); 'unavailable' = rows from older
-- versions without content. Every AI request stores its duration and, on failure, the reason, so the
-- AI metrics are computed from stored data.
CREATE TABLE IF NOT EXISTS ai_outputs (
    id          BIGSERIAL PRIMARY KEY,
    analysis_id BIGINT REFERENCES analyses (id) ON DELETE CASCADE,
    incident_id BIGINT REFERENCES incidents (id) ON DELETE CASCADE,
    output_type TEXT NOT NULL CHECK (output_type IN ('incident_explanation', 'analysis_summary')),
    status      TEXT NOT NULL CHECK (status IN ('success', 'fallback', 'unavailable')),
    content     TEXT,
    model_name  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (status = 'unavailable' OR content IS NOT NULL),
    CHECK ((output_type = 'incident_explanation' AND incident_id IS NOT NULL)
        OR (output_type = 'analysis_summary' AND analysis_id IS NOT NULL))
);

-- Upgrade path for databases created before the AI evaluation work: new columns and the new status.
ALTER TABLE ai_outputs ADD COLUMN IF NOT EXISTS latency_ms INTEGER CHECK (latency_ms >= 0);
ALTER TABLE ai_outputs ADD COLUMN IF NOT EXISTS attempts SMALLINT CHECK (attempts BETWEEN 0 AND 2);
ALTER TABLE ai_outputs ADD COLUMN IF NOT EXISTS failure_reason TEXT;
ALTER TABLE ai_outputs DROP CONSTRAINT IF EXISTS ai_outputs_status_check;
ALTER TABLE ai_outputs ADD CONSTRAINT ai_outputs_status_check
    CHECK (status IN ('success', 'fallback', 'unavailable'));
CREATE INDEX IF NOT EXISTS ai_outputs_created ON ai_outputs (created_at);

-- Record of Telegram alerts sent (FR-22, FR-25 to FR-28). Used for the cooldown checks.
CREATE TABLE IF NOT EXISTS sent_alerts (
    id          BIGSERIAL PRIMARY KEY,
    alert_type  TEXT NOT NULL
                CHECK (alert_type IN ('CRITICAL_INCIDENT', 'HTTP_500_BURST', 'AI_FAILURES',
                                      'BACKEND_DOWN', 'METRIC_BREACH', 'METRIC_RESOLVED')),
    alert_key   TEXT NOT NULL,           -- for example "incident:42", "metric:M2"
    incident_id BIGINT REFERENCES incidents (id) ON DELETE SET NULL,
    metric      TEXT,                    -- M1..M6 for metric alerts (MONITORING.md)
    value       DOUBLE PRECISION,
    threshold   DOUBLE PRECISION,
    message     TEXT,                    -- the text that was sent (never log content)
    sent_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Upgrade path for databases created before metric alerts (MONITORING.md): the CHECK on
-- alert_type is replaced by name, and the new columns are added.
ALTER TABLE sent_alerts ADD COLUMN IF NOT EXISTS metric TEXT;
ALTER TABLE sent_alerts ADD COLUMN IF NOT EXISTS value DOUBLE PRECISION;
ALTER TABLE sent_alerts ADD COLUMN IF NOT EXISTS threshold DOUBLE PRECISION;
ALTER TABLE sent_alerts ADD COLUMN IF NOT EXISTS message TEXT;
ALTER TABLE sent_alerts DROP CONSTRAINT IF EXISTS sent_alerts_alert_type_check;
ALTER TABLE sent_alerts ADD CONSTRAINT sent_alerts_alert_type_check
    CHECK (alert_type IN ('CRITICAL_INCIDENT', 'HTTP_500_BURST', 'AI_FAILURES',
                          'BACKEND_DOWN', 'METRIC_BREACH', 'METRIC_RESOLVED'));

-- FR-28b: at most one Critical alert per incident. The database enforces this too.
CREATE UNIQUE INDEX IF NOT EXISTS sent_alerts_one_critical_per_incident
    ON sent_alerts (incident_id)
    WHERE alert_type = 'CRITICAL_INCIDENT';

-- Sign-in (D-16). Users are created with scripts/manage_users.py; there are no seed users.
-- password_hash is "scrypt$n$r$p$salt$hash" (never the password). Two roles: analyst changes
-- data (upload, status, AI); viewer only reads.
CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9_.-]{3,32}$'),
    password_hash TEXT NOT NULL CHECK (password_hash LIKE 'scrypt$%'),
    role          TEXT NOT NULL CHECK (role IN ('analyst', 'viewer')),
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Server-side sessions. Only the SHA-256 of the cookie token is stored, so a copy of this
-- table cannot be used to sign in. Deleting a user deletes their sessions.
CREATE TABLE IF NOT EXISTS sessions (
    token_hash CHAR(64) PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    user_id    BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    CHECK (expires_at > created_at)
);

-- Who uploaded an analysis and who last changed an incident's status (audit, D-16).
-- SET NULL keeps the data when a user is deleted.
ALTER TABLE analyses ADD COLUMN IF NOT EXISTS created_by BIGINT REFERENCES users (id) ON DELETE SET NULL;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS status_changed_by BIGINT REFERENCES users (id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS sessions_expires_at ON sessions (expires_at);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id);
CREATE INDEX IF NOT EXISTS sent_alerts_key_sent_at ON sent_alerts (alert_key, sent_at);
CREATE INDEX IF NOT EXISTS parsed_events_analysis ON parsed_events (analysis_id);
CREATE INDEX IF NOT EXISTS incidents_analysis ON incidents (analysis_id);
CREATE INDEX IF NOT EXISTS incidents_status ON incidents (status);
CREATE INDEX IF NOT EXISTS incidents_severity_created ON incidents (severity, created_at);
CREATE INDEX IF NOT EXISTS ai_outputs_incident ON ai_outputs (incident_id);
CREATE INDEX IF NOT EXISTS ai_outputs_analysis ON ai_outputs (analysis_id);
