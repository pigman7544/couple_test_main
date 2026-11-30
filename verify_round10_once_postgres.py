"""Free HTTP verification on a fresh, disposable local PostgreSQL cluster."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
from threading import Event, Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg

from rs_gpt_server import ADMIN_ONCE_API, Handler, RENDER_SERVICE_ID, TRIAL_API
from rs_round10_budget import RESERVATION_MICRO_USD, verify_round10_ledger


@contextmanager
def http_server():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


def verify(port):
    pg = {"host": "127.0.0.1", "port": port, "dbname": "postgres"}
    with psycopg.connect(**pg, user="round10_test_owner", autocommit=True) as owner:
        for migration in ("rs_gpt_init_neon.sql", "rs_round10_neon.sql", "rs_round10_once_neon.sql"):
            owner.execute(Path(__file__).with_name(migration).read_text(encoding="utf-8"))

        admin, token = secrets.token_hex(32), secrets.token_hex(32)
        env = {"RENDER": "true", "RENDER_SERVICE_ID": RENDER_SERVICE_ID,
               "RS_GPT_ADMIN_TOKEN": admin, "RS_GPT_ROUND10_LIVE": "0",
               "RS_GPT_ROUND10_ONCE_SHA256": sha256(token.encode()).hexdigest(),
               "RS_GPT_ROUND10_API_KEY": "stub-only", "RS_GPT_BUDGET_DSN": "test-only"}
        input_data = {"a": {"name": "윤하", "date": "1985-01-11", "time": "16:00", "gender": "female"},
                      "b": {"name": "도현", "date": "1992-04-30", "time": "01:00", "gender": "male"},
                      "mode": "live"}
        headers = {"Authorization": f"Bearer {admin}", "X-RS-GPT-Once": token,
                   "Content-Type": "application/json"}
        entered, release = Event(), Event()

        def post(origin, path=ADMIN_ONCE_API, sent=headers):
            request = Request(origin + path, json.dumps(input_data).encode(), sent)
            try:
                with urlopen(request, timeout=10) as response:
                    return response.status, json.load(response)
            except HTTPError as exc:
                with exc:
                    body = exc.read()
                    assert all(value.encode() not in body for value in (admin, token, "stub-only"))
                    return exc.code, json.loads(body)["code"]

        def usage():
            return owner.execute("""
                SELECT (SELECT count(*) FROM rs_gpt_ledger.round10_once),
                       count(*), coalesce(sum(micro_usd), 0)
                FROM rs_gpt_ledger.round10_reservations
            """).fetchone()

        def fail_send(*args, **kwargs):
            assert usage() == (1, 1, RESERVATION_MICRO_USD)
            entered.set()
            assert release.wait(5)
            raise TimeoutError

        def runtime():
            return psycopg.connect(**pg, user="rs_gpt_runtime")

        with (patch.dict(os.environ, env, clear=True),
              patch("rs_round10_budget.connect_render_ledger", runtime),
              patch("rs_gpt.build_opener") as opener):
            transport = opener.return_value.open
            transport.side_effect = fail_send
            with http_server() as origin:
                with urlopen(origin + TRIAL_API, timeout=5) as response:
                    assert json.load(response) == {"gpt_enabled": False}
                assert post(origin, TRIAL_API) == (503, "disabled")
                assert post(origin, sent={**headers, "Authorization": ""}) == (403, "forbidden")
                assert post(origin, sent={**headers, "X-RS-GPT-Once": "0" * 64}) == (403, "forbidden")
                assert post(origin) == (503, "disabled")
                assert verify_round10_ledger()["one_time_consumed"] is False
                assert usage() == (0, 0, 0)

                owner.execute("UPDATE rs_gpt_ledger.round10_control SET enabled = true")
                owner.execute("ALTER TABLE rs_gpt_ledger.round10_reservations ADD CHECK (false)")
                assert post(origin) == (503, "budget_store")
                assert usage() == (0, 0, 0)
                owner.execute("ALTER TABLE rs_gpt_ledger.round10_reservations DROP CONSTRAINT round10_reservations_check")
                owner.execute("INSERT INTO rs_gpt_ledger.round10_reservations (micro_usd) VALUES (734000), (734000)")
                assert post(origin) == (429, "budget")
                assert usage() == (0, 2, 2 * RESERVATION_MICRO_USD)
                owner.execute("TRUNCATE rs_gpt_ledger.round10_reservations")
                transport.assert_not_called()

                with ThreadPoolExecutor(max_workers=1) as pool:
                    first = pool.submit(post, origin)
                    try:
                        assert entered.wait(5)
                        assert post(origin) == (429, "busy")
                    finally:
                        release.set()
                    assert first.result() == (504, "network")
                assert post(origin) == (409, "consumed")

            with http_server() as restarted:
                assert post(restarted) == (409, "consumed")
                assert verify_round10_ledger()["one_time_consumed"] is True
                assert usage() == (1, 1, RESERVATION_MICRO_USD)
                transport.assert_called_once()
                for statement in ("DELETE FROM rs_gpt_ledger.round10_once",
                                  "TRUNCATE rs_gpt_ledger.round10_once",
                                  "UPDATE rs_gpt_ledger.round10_once SET singleton = true"):
                    with runtime() as db:
                        try:
                            db.execute(statement)
                        except psycopg.errors.InsufficientPrivilege:
                            db.rollback()
                        else:
                            raise AssertionError("Runtime can reset the spent grant")
                owner.execute("UPDATE rs_gpt_ledger.round10_control SET enabled = false")
                owner.execute("REVOKE INSERT (singleton) ON rs_gpt_ledger.round10_once FROM rs_gpt_runtime")
                with patch.dict(os.environ, {"RS_GPT_ROUND10_ONCE_SHA256": ""}):
                    assert post(restarted) == (403, "forbidden")
                assert usage() == (1, 1, RESERVATION_MICRO_USD)
    print("PostgreSQL + HTTP verified. Transport stub called exactly once.")


if __name__ == "__main__":
    verify(int(sys.argv[1]))
