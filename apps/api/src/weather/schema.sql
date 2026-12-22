-- Idempotent: applied on every API start-up.

CREATE TABLE IF NOT EXISTS collection_runs (
    id                 uuid        PRIMARY KEY,
    requested_cities   text[]      NOT NULL,
    readings_collected integer     NOT NULL CHECK (readings_collected >= 0),
    failures           jsonb       NOT NULL DEFAULT '[]',
    started_at         timestamptz NOT NULL,
    finished_at        timestamptz NOT NULL CHECK (finished_at >= started_at)
);

-- One row per city and observation time. Open-Meteo refreshes "current" every 15 minutes, so
-- collecting twice in the same window updates the row instead of duplicating it.
CREATE TABLE IF NOT EXISTS weather_readings (
    city             text             NOT NULL,
    observed_at      timestamptz      NOT NULL,
    country_code     text,
    latitude         double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude        double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    temperature_c    double precision NOT NULL,
    humidity_percent double precision NOT NULL CHECK (humidity_percent BETWEEN 0 AND 100),
    wind_speed_mps   double precision NOT NULL CHECK (wind_speed_mps >= 0),
    run_id           uuid             NOT NULL REFERENCES collection_runs (id),
    PRIMARY KEY (city, observed_at)
);

CREATE INDEX IF NOT EXISTS weather_readings_run_id_idx ON weather_readings (run_id);
