import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from rs_gpt import ExperimentError
from rs_round10_budget import RESERVATION_MICRO_USD, RENDER_SERVICE_ID, check_allowance, round10_budget


class Round10BudgetTests(unittest.TestCase):
    def test_lifetime_money_and_count_limits_are_independent(self):
        check_allowance(True, 0, 0)
        check_allowance(True, 1, RESERVATION_MICRO_USD)
        for state, code in [((False, 0, 0), "disabled"),
                            ((True, 2, 0), "budget"),
                            ((True, 1, 766001), "budget")]:
            with self.subTest(state=state), self.assertRaises(ExperimentError) as block:
                check_allowance(*state)
            self.assertEqual(block.exception.code, code)

    def test_admission_commits_before_dispatch_and_retains_reservation_on_timeout(self):
        store = MagicMock()
        store.return_value.__enter__.return_value = db = MagicMock()
        events = []
        db.commit.side_effect = lambda: events.append("commit")
        db.execute.return_value.fetchone.return_value = (True,)
        env = {"RENDER": "true", "RENDER_SERVICE_ID": RENDER_SERVICE_ID, "RS_GPT_ROUND10_LIVE": "0"}
        psycopg = SimpleNamespace(Error=type("DatabaseError", (Exception,), {}))
        with (patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, {"psycopg": psycopg}),
              patch("rs_round10_budget.connect_render_ledger", store),
              patch("rs_round10_budget.read_state", side_effect=[(True, 0, 0), (True, 1, RESERVATION_MICRO_USD),
                                                                (True, 1, RESERVATION_MICRO_USD),
                                                                (False, 2, 2 * RESERVATION_MICRO_USD)])):
            with self.assertRaises(TimeoutError), round10_budget(1):
                events.append("dispatch")
                raise TimeoutError()
            with self.assertRaises(ExperimentError) as killed, round10_budget(1):
                self.fail("kill switch allowed dispatch")
            self.assertEqual(killed.exception.code, "disabled")
            db.execute.return_value.fetchone.return_value = (False,)
            with self.assertRaises(ExperimentError) as busy, round10_budget(1):
                self.fail("lock contention allowed dispatch")
            self.assertEqual(busy.exception.code, "busy")
        self.assertEqual(events, ["commit", "dispatch", "commit"])
        inserts = [c.args for c in db.execute.call_args_list if c.args[0].startswith("INSERT")]
        self.assertEqual([args[1] for args in inserts], [(RESERVATION_MICRO_USD,)] * 2)
