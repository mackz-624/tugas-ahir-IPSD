-- ============================================================================
-- schema.sql — Time-Windowed Earthquake Data Platform (Supabase PostgreSQL)
-- ============================================================================

-- 1. Tabel Audit Eksekusi Pipeline (dibuat pertama karena dirujuk FK tabel lain)
CREATE TABLE IF NOT EXISTS pipeline_run_audit (
    run_id                 TEXT PRIMARY KEY,
    window_start_utc       TIMESTAMPTZ NOT NULL,
    window_end_utc         TIMESTAMPTZ NOT NULL,
    raw_count              INTEGER NOT NULL DEFAULT 0,
    clean_count            INTEGER NOT NULL DEFAULT 0,
    rejected_count         INTEGER NOT NULL DEFAULT 0,
    upserted_count         INTEGER NOT NULL DEFAULT 0,
    execution_duration_sec DOUBLE PRECISION NOT NULL DEFAULT 0,
    status                 VARCHAR(20) NOT NULL CHECK (status IN ('RUNNING', 'SUCCESS', 'PARTIAL', 'FAILED')),
    error_message          TEXT,
    created_at_utc         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Clean Fact Table (Level Event)
CREATE TABLE IF NOT EXISTS fact_earthquakes (
    event_id           TEXT PRIMARY KEY,
    event_time_utc     TIMESTAMPTZ NOT NULL,
    updated_time_utc   TIMESTAMPTZ,
    event_date_utc     DATE NOT NULL,
    event_hour_utc     SMALLINT NOT NULL CHECK (event_hour_utc BETWEEN 0 AND 23),
    day_of_week        VARCHAR(15) NOT NULL,
    day_of_week_num    SMALLINT NOT NULL CHECK (day_of_week_num BETWEEN 1 AND 7), -- 1=Minggu..7=Sabtu (PySpark dayofweek)
    latitude           DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude          DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    depth_km           DOUBLE PRECISION NOT NULL CHECK (depth_km >= 0),
    magnitude          DOUBLE PRECISION NOT NULL CHECK (magnitude >= 0),
    mag_type           VARCHAR(20),
    magnitude_category VARCHAR(20) NOT NULL,
    depth_category     VARCHAR(20) NOT NULL,
    place_raw          TEXT,
    region_country     TEXT NOT NULL DEFAULT 'Unknown',
    event_type         VARCHAR(50) NOT NULL DEFAULT 'earthquake',
    tsunami_flag       BOOLEAN NOT NULL DEFAULT FALSE,
    alert_level        VARCHAR(20) NOT NULL DEFAULT 'none',
    significance       INTEGER,
    felt_reports       INTEGER,
    status             VARCHAR(30),
    last_run_id        TEXT REFERENCES pipeline_run_audit(run_id),
    ingested_at_utc    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Tabel Quarantine (Record Ditolak beserta Alasan Spesifik)
CREATE TABLE IF NOT EXISTS fact_earthquakes_quarantine (
    quarantine_id      BIGSERIAL PRIMARY KEY,
    run_id             TEXT NOT NULL REFERENCES pipeline_run_audit(run_id),
    event_id           TEXT,
    failed_rule        VARCHAR(100) NOT NULL,
    rejection_reason   TEXT NOT NULL,
    event_time_raw     TEXT,
    magnitude_raw      TEXT,
    depth_raw          TEXT,
    latitude_raw       TEXT,
    longitude_raw      TEXT,
    raw_payload        JSONB,
    quarantined_at_utc TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. Summary Table: Agregasi per Kategori Magnitudo
CREATE TABLE IF NOT EXISTS agg_by_magnitude (
    magnitude_category VARCHAR(20) PRIMARY KEY,
    event_count        INTEGER NOT NULL DEFAULT 0,
    avg_magnitude      DOUBLE PRECISION,
    max_magnitude      DOUBLE PRECISION,
    avg_depth_km       DOUBLE PRECISION,
    tsunami_count      INTEGER NOT NULL DEFAULT 0,
    avg_significance   DOUBLE PRECISION,
    updated_at_utc     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Summary Table: Agregasi per Kategori Kedalaman
CREATE TABLE IF NOT EXISTS agg_by_depth (
    depth_category   VARCHAR(20) PRIMARY KEY,
    event_count      INTEGER NOT NULL DEFAULT 0,
    avg_depth_km     DOUBLE PRECISION,
    avg_magnitude    DOUBLE PRECISION,
    max_magnitude    DOUBLE PRECISION,
    tsunami_count    INTEGER NOT NULL DEFAULT 0,
    avg_significance DOUBLE PRECISION,
    updated_at_utc   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. Summary Table: Tren Harian & Per Jam UTC
CREATE TABLE IF NOT EXISTS agg_daily_hourly_utc (
    event_date_utc DATE NOT NULL,
    event_hour_utc SMALLINT NOT NULL CHECK (event_hour_utc BETWEEN 0 AND 23),
    event_count    INTEGER NOT NULL DEFAULT 0,
    avg_magnitude  DOUBLE PRECISION,
    max_magnitude  DOUBLE PRECISION,
    tsunami_count  INTEGER NOT NULL DEFAULT 0,
    updated_at_utc TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (event_date_utc, event_hour_utc)
);

-- 7. Summary Table: Agregasi per Negara / Wilayah
CREATE TABLE IF NOT EXISTS agg_by_region (
    region_country     TEXT PRIMARY KEY,
    event_count        INTEGER NOT NULL DEFAULT 0,
    avg_magnitude      DOUBLE PRECISION,
    max_magnitude      DOUBLE PRECISION,
    avg_depth_km       DOUBLE PRECISION,
    shallow_count      INTEGER NOT NULL DEFAULT 0,
    intermediate_count INTEGER NOT NULL DEFAULT 0,
    deep_count         INTEGER NOT NULL DEFAULT 0,
    tsunami_count      INTEGER NOT NULL DEFAULT 0,
    avg_significance   DOUBLE PRECISION,
    updated_at_utc     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index untuk mempercepat filter multi-kolom di Streamlit & query analitik
CREATE INDEX IF NOT EXISTS idx_fact_eq_event_time ON fact_earthquakes (event_time_utc);
CREATE INDEX IF NOT EXISTS idx_fact_eq_event_date ON fact_earthquakes (event_date_utc);
CREATE INDEX IF NOT EXISTS idx_fact_eq_region     ON fact_earthquakes (region_country);
CREATE INDEX IF NOT EXISTS idx_fact_eq_mag_depth  ON fact_earthquakes (magnitude_category, depth_category);
CREATE INDEX IF NOT EXISTS idx_fact_eq_risk       ON fact_earthquakes (tsunami_flag, alert_level);
CREATE INDEX IF NOT EXISTS idx_quarantine_run     ON fact_earthquakes_quarantine (run_id, failed_rule);
CREATE INDEX IF NOT EXISTS idx_audit_created      ON pipeline_run_audit (created_at_utc DESC);