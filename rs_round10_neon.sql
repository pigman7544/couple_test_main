BEGIN;

CREATE TABLE IF NOT EXISTS rs_gpt_ledger.round10_control (
    singleton boolean PRIMARY KEY CHECK (singleton),
    enabled boolean NOT NULL DEFAULT false
);
INSERT INTO rs_gpt_ledger.round10_control (singleton) VALUES (true)
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS rs_gpt_ledger.round10_reservations (
    reserved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    micro_usd integer NOT NULL CHECK (micro_usd = 734000)
);

REVOKE ALL ON rs_gpt_ledger.round10_control, rs_gpt_ledger.round10_reservations FROM PUBLIC;
GRANT SELECT ON rs_gpt_ledger.round10_control TO rs_gpt_runtime;
GRANT SELECT, INSERT ON rs_gpt_ledger.round10_reservations TO rs_gpt_runtime;
COMMIT;
