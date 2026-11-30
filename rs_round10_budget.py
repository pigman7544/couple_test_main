"""Round 10 reservations persist for the entire experiment, including timeouts."""

from contextlib import contextmanager
import logging
import os

from rs_gpt import ExperimentError
from rs_gpt_budget import LOCK_ID, RENDER_SERVICE_ID, connect_render_ledger

# $6 / M input (includes cache-write margin), $20 / M output.
# 104k input bound includes 4k framing allowance above the 100k UTF-8 body cap.
RESERVATION_MICRO_USD = 104_000 * 6 + 5_500 * 20
FX_KRW_PER_USD = 2_000  # Planning rate with FX, tax and fee margin.
APP_BUDGET_KRW = 3_000
MAX_ATTEMPTS = 2
LOG = logging.getLogger(__name__)


def check_allowance(enabled, attempts, reserved):
    if enabled is not True:
        raise ExperimentError("disabled", "관리자가 실시간 집필을 중지했습니다.", 503)
    if (attempts >= MAX_ATTEMPTS
            or (reserved + RESERVATION_MICRO_USD) * FX_KRW_PER_USD > APP_BUDGET_KRW * 1_000_000):
        raise ExperimentError("budget", "이번 실험의 실시간 집필 한도에 도달했습니다.", 429)


def lock(db):
    if not db.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]:
        raise ExperimentError("busy", "다른 원고를 작성 중입니다. 잠시 뒤 다시 시도해 주세요.", 429)


def read_state(db):
    row = db.execute("SELECT enabled FROM rs_gpt_ledger.round10_control WHERE singleton").fetchone()
    attempts, reserved = db.execute("""SELECT COUNT(*), COALESCE(SUM(micro_usd), 0)
        FROM rs_gpt_ledger.round10_reservations""").fetchone()
    return bool(row and row[0]), attempts, reserved


@contextmanager
def round10_budget(request_reservation):
    import psycopg

    if (os.environ.get("RENDER") != "true" or os.environ.get("RENDER_SERVICE_ID") != RENDER_SERVICE_ID
            or os.environ.get("RS_GPT_ROUND10_LIVE") == "1"):
        raise ExperimentError("disabled", "실험 서버의 실시간 집필이 중지되었습니다.", 503)
    if not 0 < request_reservation <= RESERVATION_MICRO_USD:
        raise ExperimentError("budget", "요청 비용을 안전하게 예약할 수 없습니다.", 503)
    try:
        with connect_render_ledger() as db:
            lock(db)
            check_allowance(*read_state(db))
            db.execute("SET LOCAL synchronous_commit = on")
            claimed = db.execute("""
                INSERT INTO rs_gpt_ledger.round10_once (singleton) VALUES (true)
                ON CONFLICT (singleton) DO NOTHING RETURNING singleton
            """).fetchone()
            if claimed is None:
                raise ExperimentError("consumed", "일회용 집필 권한을 이미 사용했습니다.", 409)
            db.execute("INSERT INTO rs_gpt_ledger.round10_reservations (micro_usd) VALUES (%s)",
                       (RESERVATION_MICRO_USD,))
            db.commit()
            # Re-read after commit so a concurrent kill prevents dispatch where possible.
            enabled, attempts, reserved = read_state(db)
            if not enabled:
                raise ExperimentError("disabled", "관리자가 실시간 집필을 중지했습니다.", 503)
            LOG.info("round10 reservation attempt=%s reserved_micro_usd=%s", attempts, reserved)
            yield
    except psycopg.Error:
        raise ExperimentError("budget_store", "호출 한도를 확인할 수 없습니다.", 503) from None


def require_block(expected_code, expected_status, check, *args):
    try:
        check(*args)
    except ExperimentError as exc:
        if (exc.code, exc.status) == (expected_code, expected_status):
            return
        raise
    raise ExperimentError("budget_store", "발송 차단 검증에 실패했습니다.", 503)


def verify_round10_ledger():
    import psycopg

    try:
        with connect_render_ledger() as db:
            lock(db)
            with connect_render_ledger() as other:
                require_block("busy", 429, lock, other)
            with db.transaction(force_rollback=True):
                excessive = db.execute("""
                    SELECT has_schema_privilege('rs_gpt_ledger', 'CREATE')
                       OR has_table_privilege('rs_gpt_ledger.round10_reservations', 'UPDATE, DELETE, TRUNCATE')
                       OR has_table_privilege('rs_gpt_ledger.round10_control', 'INSERT, UPDATE, DELETE, TRUNCATE')
                       OR has_table_privilege('rs_gpt_ledger.round10_once', 'DELETE, TRUNCATE, TRIGGER')
                       OR has_any_column_privilege('rs_gpt_ledger.round10_once', 'UPDATE')
                """).fetchone()[0]
                if excessive:
                    raise ExperimentError("budget_store", "원장 접속 권한을 확인해 주세요.", 503)
                enabled, attempts, reserved = read_state(db)
                consumed = db.execute(
                    "SELECT EXISTS (SELECT singleton FROM rs_gpt_ledger.round10_once)"
                ).fetchone()[0]
                if not consumed:
                    db.execute(
                        "INSERT INTO rs_gpt_ledger.round10_once (singleton) VALUES (true)"
                    )
                if not enabled:
                    require_block("disabled", 503, check_allowance, enabled, attempts, reserved)
                for _ in range(max(1, MAX_ATTEMPTS - attempts)):
                    db.execute("INSERT INTO rs_gpt_ledger.round10_reservations (micro_usd) VALUES (%s)",
                               (RESERVATION_MICRO_USD,))
                _, test_attempts, test_reserved = read_state(db)
                require_block("budget", 429, check_allowance, True, test_attempts, test_reserved)
                # Fixed reservation rows reach the count limit before the amount limit.
                # Keep the count below its limit to exercise the independent amount check.
                over_budget = APP_BUDGET_KRW * 1_000_000 // FX_KRW_PER_USD
                require_block("budget", 429, check_allowance, True, 1,
                              over_budget - RESERVATION_MICRO_USD + 1)
            return {"enabled": enabled, "attempts": attempts, "reserved_micro_usd": reserved,
                    "one_time_consumed": consumed,
                    "application_cap_krw": APP_BUDGET_KRW, "max_attempts": MAX_ATTEMPTS,
                    "checks": {"concurrency": "busy", "kill_switch": None if enabled else "disabled",
                               "attempt_limit": "budget", "amount_limit_simulated": "budget"}}
    except psycopg.Error:
        raise ExperimentError("budget_store", "호출 원장을 확인할 수 없습니다.", 503) from None
