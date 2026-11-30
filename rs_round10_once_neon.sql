BEGIN;

CREATE TABLE IF NOT EXISTS rs_gpt_ledger.round10_once (
    singleton boolean PRIMARY KEY CHECK (singleton),
    consumed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

REVOKE ALL ON rs_gpt_ledger.round10_once FROM PUBLIC, rs_gpt_runtime;
GRANT SELECT (singleton), INSERT (singleton) ON rs_gpt_ledger.round10_once TO rs_gpt_runtime;

COMMIT;
