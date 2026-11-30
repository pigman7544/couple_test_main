import json
import threading
import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from rs_gpt import ROOT, ExperimentError, GroundingError, PROFILES, birth_payload, call_reservation, check_claims, fixed_case, run_report, validate, validate_personalized
from rs_gpt_budget import (
    MONTHLY_MICRO_USD, RENDER_SERVICE_ID, check_budget, init_local_budget,
    local_budget, month_start, monthly_call_limit,
)
from matcher import DB
from rs_gpt_server import EDITORIAL_SAMPLE_API, READ_API, GroundingDiagnostic, Handler


class ReviewManuscriptTests(unittest.TestCase):
    def test_direct_palace_clash_fixture_and_wrong_pillar(self):
        path = ROOT / "docs/rs-gpt-review/02-haewon-jian.json"
        sample = json.loads(path.read_text(encoding="utf-8"))
        report, payload = sample["report"], sample["payload"]
        self.assertEqual(validate_personalized(report, payload)["paragraphs"], 17)
        clash = report["chapters"][1]["paragraphs"][5]
        clash["text"] = clash["text"].replace("지안님의 일지", "지안님의 월지")
        with self.assertRaises(GroundingError) as error:
            validate_personalized(report, payload)
        self.assertEqual(error.exception.diagnostic["rule"], "pillar_symbol_mismatch")


class RsGptBudgetTests(unittest.TestCase):
    def test_target_override_preserves_default_and_separate_spend_cap(self):
        with patch.dict("os.environ", {
            "RENDER": "true", "RENDER_SERVICE_ID": "other",
            "RS_GPT_MONTHLY_CALLS": "5",
        }):
            self.assertEqual(monthly_call_limit(), 3)
            with self.assertRaisesRegex(ExperimentError, "한도"):
                check_budget(3, 1_029_000, 300, 343_000)
            with patch.dict("os.environ", {"RENDER_SERVICE_ID": RENDER_SERVICE_ID}):
                self.assertEqual(monthly_call_limit() - 3, 2)
                check_budget(3, 1_029_000, 300, 343_000)
                check_budget(4, 1_372_000, 300, 343_000)
                with self.assertRaisesRegex(ExperimentError, "한도"):
                    check_budget(5, 1_715_000, 300, 343_000)
                check_budget(0, MONTHLY_MICRO_USD - 343_000, 300, 343_000)
                with self.assertRaisesRegex(ExperimentError, "한도"):
                    check_budget(0, MONTHLY_MICRO_USD - 342_999, 300, 343_000)
                with self.assertRaisesRegex(ExperimentError, "5분"):
                    check_budget(3, 1_029_000, 299, 343_000)
                with patch.dict("os.environ", {"RS_GPT_MONTHLY_CALLS": "invalid"}):
                    self.assertEqual(monthly_call_limit(), 3)

    def test_existing_month_boundary_in_korea(self):
        kst = timezone(timedelta(hours=9))
        rollover = datetime(2026, 12, 1, 9, tzinfo=kst)
        self.assertEqual(month_start(rollover - timedelta(microseconds=1)),
                         datetime(2026, 11, 1, tzinfo=timezone.utc))
        self.assertEqual(month_start(rollover), rollover)


class RsGptTests(unittest.TestCase):
    token = "test-admin-token-" * 3
    births = {
        "a": {"name": "민준", "date": "1992-03-18", "time": "", "gender": "male"},
        "b": {"name": "서연", "date": "1992-04-30", "time": "", "gender": "female"},
    }
    def setUp(self):
        local = patch.dict("os.environ", {"RENDER": "false"})
        local.start()
        self.addCleanup(local.stop)

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def post(self, mode, profile="sol-61", token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return urlopen(Request(
            self.origin + "/api/rs-gpt",
            json.dumps({"mode": mode, "profile": profile}).encode(),
            headers,
        ), timeout=5)

    def post_admin(self, token=None, births=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return urlopen(Request(self.origin + "/api/rs-gpt/admin",
                               json.dumps(births or self.births).encode(), headers), timeout=5)

    @patch("rs_gpt.request_openai", side_effect=AssertionError("provider called"))
    def test_local_manuscripts_across_40_birth_pairs(self, provider):
        from datetime import date, timedelta
        from random import Random
        from rs_gpt import SENTENCE_END
        from matcher import DB

        stems = "甲乙丙丁戊己庚辛壬癸"
        principals = dict(zip("子丑寅卯辰巳午未申酉戌亥", "癸己甲乙戊丙丁己庚辛戊壬"))
        gods = ("비견 겁재", "식신 상관", "편재 정재", "편관 정관", "편인 정인")

        def role(viewer, target):
            a, b = stems.index(viewer), stems.index(target)
            return gods[(b // 2 - a // 2) % 5].split()[(a + b) % 2]

        def person(day, time, name, gender):
            return {"date": day.isoformat(), "time": time, "name": name, "gender": gender}

        rng = Random(39)
        dates = [
            (date(1992, 3, 18), date(1992, 4, 30), "", ""),
            (date(2000, 2, 29), date(2000, 2, 29), "", ""),
            (date(1992, 3, 18), date(1992, 3, 18), "02:00", "20:00"),
            (date(1960, 2, 4), date(2002, 10, 1), "", "12:00"),
            (date(2024, 2, 4), date(2024, 2, 4), "05:00", "23:59"),
            (date(2024, 2, 4), date(2024, 2, 4), "", ""),
            (date(1000, 3, 1), date(2050, 12, 31), "00:00", "23:59"),
        ]
        start = date(1960, 1, 1)
        for i in range(33):
            dates.append((start + timedelta(days=rng.randrange(23000)),
                          start + timedelta(days=rng.randrange(23000)),
                          "" if i % 3 == 0 else f"{rng.randrange(24):02d}:30",
                          "" if i % 5 == 0 else f"{rng.randrange(24):02d}:00"))
        signatures, advice_signatures = set(), set()
        cross_roles, palace_roles, relations, works = set(), set(), set(), set()
        for index, (a, b, ta, tb) in enumerate(dates):
            with self.subTest(index=index, dates=(a, b), times=(ta, tb)), patch.dict(
                "os.environ", {"RS_GPT_ADMIN_TOKEN": self.token, "RS_GPT_LIVE": "0"}
            ):
                request = {"mode": "local", "a": person(a, ta, "가람", "male"),
                           "b": person(b, tb, "가람" if index == 1 else "나래",
                                       ("female", "other", "")[index % 3])}
                with self.post_admin(self.token, request) as response:
                    data = json.load(response)
                self.assertEqual(data["mode"], "local")
                facts, charts, chapters = data["facts"], data["charts"], data["chapters"]
                for owner, other, clock in (("a", "b", ta), ("b", "a", tb)):
                    chart = charts[owner]
                    master = chart["day_master"]
                    other_master = charts[other]["day_master"]
                    branch = chart["pillars"]["day"][1]
                    palace = facts[f"{owner}.palace"]
                    self.assertEqual(palace["principal_stem"], principals[branch])
                    self.assertEqual(palace["ten_god"], role(master, principals[branch]))
                    self.assertEqual(facts[f"{other}.reads.{owner}.palace"]["ten_god"],
                                     role(other_master, principals[branch]))
                    cross = role(master, other_master)
                    self.assertEqual(facts[f"pair.{owner}.reads.{other}"]["ten_god"], cross)
                    if f"{owner}.partner" in facts:
                        expected = {"male": ("편재", "정재"), "female": ("편관", "정관")}
                        self.assertEqual(facts[f"{owner}.partner"]["cross_is_partner_star"],
                                         cross in expected[request[owner]["gender"]])
                    else:
                        self.assertNotIn(request[owner]["gender"], {"male", "female"})
                    self.assertEqual(chart["pillars"]["hour"] is None, not clock)
                    cross_roles.add(cross)
                    palace_roles.add(palace["ten_god"])
                for fact in facts.values():
                    for source in fact.get("sources", ()):
                        pillar = charts[source["person"]]["pillars"][source["pillar"]]
                        self.assertIsNotNone(pillar)
                        self.assertEqual(source["symbol"], pillar[fact["layer"] == "branch"])
                direct = facts["pair.palaces"]["direct_branch_relation_ids"]
                relations.update(facts[ref]["kind"] for ref in direct)
                branch_pair = {chart["pillars"]["day"][1] for chart in charts.values()}
                for domain, pairs in (("육합", ("子丑", "寅亥", "卯戌", "辰酉", "巳申", "午未")),
                                      ("육충", ("子午", "丑未", "寅申", "卯酉", "辰戌", "巳亥"))):
                    self.assertEqual(any(facts[ref]["kind"] == domain for ref in direct),
                                     any(branch_pair == set(pair) for pair in pairs))
                lengths = [sum(len(p["text"]) for p in c["paragraphs"]) for c in chapters]
                self.assertGreater(lengths[1], max(lengths[0], lengths[2]))
                for chapter in chapters:
                    self.assertEqual(sum(p["emphasize_lead"] for p in chapter["paragraphs"]), 1)
                    for p in chapter["paragraphs"]:
                        self.assertTrue(set(p["evidence_ids"]) <= facts.keys())
                        self.assertNotRegex(p["text"], r"쉽게 말하면|운명적|반드시|확실히|무조건|합화|ⓐ|ⓑ")
                        self.assertTrue(2 <= sum(bool(s.strip()) for s in SENTENCE_END.split(p["text"])) <= 4)
                        for owner in "ab":
                            if not request[owner]["time"]:
                                self.assertFalse(any(ref.startswith(f"{owner}.hour.") for ref in p["evidence_ids"]))
                couple = next(c for c in DB if c["id"] == data["couple"]["id"])
                story = chapters[1]["paragraphs"][-1]["text"]
                self.assertIn(couple["work"], story)
                self.assertIn(couple["name"], story)
                # Local prose paraphrases a curated event from the catalogue.
                event_markers = {
                    "c01": "처음 만나", "c02": "오작교", "c03": "무예",
                    "c06": "정체가 드러나며", "c10": "무도회", "c11": "위컴",
                    "c13": "귀향한", "c18": "부를 쌓아", "f01": "기록을 남겨요",
                    "f02": "현실에 비추어", "f03": "추천했다는 고사", "f04": "함께 모험",
                }
                self.assertIn(event_markers[couple["id"]], story)
                works.add(couple["id"])
                def without_names(paragraphs):
                    return tuple(p["text"].replace("가람님(가)", "").replace("가람님(나)", "")
                                 .replace("가람님", "").replace("나래님", "") for p in paragraphs)

                signatures.add(without_names(chapters[1]["paragraphs"]))
                advice_signatures.add(without_names(chapters[2]["paragraphs"][:3]))
                if index == 1:
                    self.assertIn("가람님(가)", chapters[0]["paragraphs"][0]["text"])
                    self.assertIn("가람님(나)", " ".join(p["text"] for p in chapters[0]["paragraphs"]))
                if index == 5:
                    self.assertIn("month", charts["a"]["unresolved"])
                    self.assertFalse(any(ref.startswith("a.month.") for ref in facts))
                    self.assertIn("계절의 지지는 보류", chapters[0]["paragraphs"][0]["text"])
                    self.assertFalse(any(ref.startswith("a.month.") for p in chapters[0]["paragraphs"]
                                         for ref in p["evidence_ids"]))
        self.assertEqual(len(signatures), 40)
        self.assertGreaterEqual(len(advice_signatures), 35)
        self.assertEqual(len(cross_roles), 10)
        self.assertEqual(len(palace_roles), 10)
        self.assertTrue({"육합", "육충"} <= relations)
        self.assertGreaterEqual(len(works), 5)
        provider.assert_not_called()

    def test_fixed_calculation(self):
        data, baseline = fixed_case()
        self.assertEqual([len(c["paragraphs"]) for c in baseline], [6, 12, 3])
        self.assertEqual(data["charts"]["a"]["pillars"],
                         dict(year="壬申", month="癸卯", day="癸巳", hour=None))
        self.assertEqual(data["charts"]["b"]["pillars"],
                         dict(year="壬申", month="甲辰", day="丙子", hour=None))
        facts = data["facts"]
        self.assertTrue(all(facts[f"{p}.palace"]["matches_other_day_master"] for p in "ab"))
        self.assertEqual([facts[f"{p}.partner"]["cross_ten_god"] for p in "ab"], ["정재", "정관"])
        self.assertEqual(facts["pair.palaces"]["direct_branch_relation_ids"], [])
        self.assertFalse(any(".hour." in ref for ref in facts))
        self.assertEqual({f["kind"] for f in facts.values() if "sources" in f},
                         {"육합", "삼합", "상형", "육해"})

    @patch("rs_gpt.urlopen")
    def test_no_key_mock_http_flow_and_live_disabled(self, provider):
        with urlopen(self.origin, timeout=5) as response:
            self.assertIn("전문 비교 내려받기", response.read().decode())
        with urlopen(self.origin + "/api/rs-gpt", timeout=5) as response:
            self.assertEqual(len(json.load(response)["baseline"]), 3)
        for profile in PROFILES:
            with self.post("mock", profile) as response:
                report = json.load(response)
            self.assertEqual(len(report["chapters"]), 3)
            self.assertEqual(report["mode"], "mock")
            self.assertEqual(report["metrics"], {"latency_ms": None, "usage": None})
        with patch.dict("os.environ", {"RS_GPT_LIVE": "1", "OPENAI_API_KEY": ""}):
            with self.assertRaises(HTTPError) as error:
                self.post("live")
            self.assertEqual(error.exception.code, 403)
        provider.assert_not_called()

    @patch("rs_gpt.build_opener")
    @patch("rs_gpt_server.round10_budget")
    def test_round10_admin_once_and_reservation_precedes_dispatch(self, budget, opener):
        from hashlib import sha256
        from rs_gpt_server import ADMIN_ONCE_API, TRIAL_API

        once = 'a' * 64
        births = {
            "a": {"name": "윤하", "date": "1985-01-11", "time": "16:00", "gender": "female"},
            "b": {"name": "도현", "date": "1992-04-30", "time": "01:00", "gender": "male"},
            "mode": "live",
        }
        config = {"RENDER": "true", "RENDER_SERVICE_ID": RENDER_SERVICE_ID,
                  "RS_GPT_ROUND10_LIVE": "0", "RS_GPT_ROUND10_API_KEY": "mock-key",
                  "RS_GPT_ROUND10_ONCE_SHA256": sha256(once.encode()).hexdigest(),
                  "RS_GPT_BUDGET_DSN": "test-only", "RS_GPT_ADMIN_TOKEN": self.token}

        def post(path, admin=None, grant=None):
            headers = {"Content-Type": "application/json"}
            if admin:
                headers["Authorization"] = f"Bearer {admin}"
            if grant:
                headers["X-RS-GPT-Once"] = grant
            req = Request(self.origin + path, json.dumps(births).encode(), headers)
            with self.assertRaises(HTTPError) as error:
                urlopen(req, timeout=5)
            return json.load(error.exception)["code"]

        with patch.dict("os.environ", config, clear=True):
            for path in (READ_API, "/api/rs-gpt/admin", TRIAL_API):
                self.assertEqual(post(path, self.token, once), "disabled")
            self.assertEqual(post(ADMIN_ONCE_API, grant=once), "forbidden")
            self.assertEqual(post(ADMIN_ONCE_API, self.token, 'b' * 64), "forbidden")
            with patch.dict("os.environ", {"RS_GPT_ROUND10_LIVE": "1"}):
                self.assertEqual(post(TRIAL_API, self.token, once), "disabled")
                self.assertEqual(post(ADMIN_ONCE_API, self.token, once), "disabled")
            with patch.dict("os.environ", {"RENDER_SERVICE_ID": "wrong"}):
                self.assertEqual(post(ADMIN_ONCE_API, self.token, once), "disabled")
            budget.assert_not_called()
            budget.side_effect = ExperimentError("budget", "budget", 429)
            self.assertEqual(post(ADMIN_ONCE_API, self.token, once), "budget")
            opener.return_value.open.assert_not_called()
            budget.side_effect = None
            budget.return_value = nullcontext()

            upstream = opener.return_value.open
            upstream.return_value.__enter__.return_value.read.return_value = b'{"status":"incomplete"}'
            for person in (births["a"], {"name": "해원", "date": "1992-03-18", "time": "", "gender": ""}):
                births["a"] = person
                self.assertEqual(post(ADMIN_ONCE_API, self.token, once), "incomplete")
            self.assertEqual(upstream.call_count, 2)
            for invocation in upstream.call_args_list:
                request = invocation.args[0]
                body = json.loads(request.data)
                self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
                self.assertFalse(body["store"])
                self.assertEqual(body["model"], "gpt-6.2-sol")
                self.assertEqual(body["max_output_tokens"], 5500)
                self.assertIn("총 18문단", body["instructions"])
                self.assertIn("trial_focus", json.loads(body["input"]))
                self.assertTrue(body["text"]["format"]["strict"])

    @patch("rs_gpt_server.verify_round10_ledger", return_value={
        "reservations": 1, "reserved_micro_usd": 343_000,
    })
    def test_ledger_check_requires_admin_and_works_with_live_disabled(self, verify):
        address = self.origin + "/api/rs-gpt/admin/ledger"
        config = {"RENDER_SERVICE_ID": "srv-dc23purl550s7381llg0",
                  "RS_GPT_ADMIN_TOKEN": self.token, "RS_GPT_LIVE": "0"}
        with patch.dict("os.environ", config):
            with self.assertRaises(HTTPError) as error:
                urlopen(address, timeout=5)
            self.assertEqual(error.exception.code, 403)
            verify.assert_not_called()
            request = Request(address, headers={"Authorization": f"Bearer {self.token}"})
            with urlopen(request, timeout=5) as response:
                self.assertEqual(json.load(response), verify.return_value)
        verify.assert_called_once_with()

    def test_admin_auth_normalizes_configured_token_with_live_disabled(self):
        address = self.origin + "/api/rs-gpt/admin"
        request = Request(address, headers={"Authorization": f"Bearer {self.token}"})
        config = {"RS_GPT_ADMIN_TOKEN": f"  {self.token}\n", "RS_GPT_LIVE": "0"}
        with patch.dict("os.environ", config):
            with urlopen(request, timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertFalse(json.load(response)["live_enabled"])
            with self.assertRaises(HTTPError) as error:
                urlopen(address, timeout=5)
            self.assertEqual(error.exception.code, 403)

    @patch("rs_gpt_server.run_report")
    @patch("rs_gpt_server.verify_round10_ledger")
    def test_admin_readiness_reports_config_blockers_without_generation(self, ledger, report):
        address = self.origin + "/api/rs-gpt/admin"
        request = Request(address, headers={"Authorization": f"Bearer {self.token}"})
        config = {"RENDER": "true", "RENDER_SERVICE_ID": "srv-dc23purl550s7381llg0",
                  "RS_GPT_ADMIN_TOKEN": self.token, "RS_GPT_ROUND10_LIVE": "0",
                  "RS_GPT_ROUND10_ONCE_SHA256": "a" * 64,
                  "RS_GPT_ROUND10_API_KEY": "test-key", "RS_GPT_BUDGET_DSN": "test-dsn"}
        for changes, blockers in (
            ({}, []),
            ({"RS_GPT_ROUND10_LIVE": "1"}, ["public_live_configured"]),
            ({"RS_GPT_ROUND10_ONCE_SHA256": ""}, ["one_time_grant_missing"]),
            ({"RS_GPT_ROUND10_API_KEY": " "}, ["provider_key_missing"]),
            ({"RS_GPT_BUDGET_DSN": ""}, ["render_ledger_missing"]),
            ({"RENDER_SERVICE_ID": "another-service"}, ["wrong_render_service"]),
        ):
            with self.subTest(changes=changes), patch.dict("os.environ", {**config, **changes}, clear=True):
                with urlopen(request, timeout=5) as response:
                    body = json.load(response)
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertEqual(body["live_enabled"], not blockers)
                    self.assertEqual(body["live_blockers"], blockers)
                with self.assertRaises(HTTPError) as error:
                    urlopen(address, timeout=5)
                self.assertEqual(error.exception.code, 403)
                self.assertNotIn("live_blockers", json.load(error.exception))
                if blockers:
                    with self.assertRaises(HTTPError) as error:
                        self.post_admin(self.token)
                    self.assertEqual(error.exception.code, 503)
        ledger.assert_not_called()
        report.assert_not_called()

    def test_admin_mixed_birth_times(self):
        config = {"RS_GPT_ADMIN_TOKEN": self.token}
        births = {**self.births, "mode": "preview", "a": {**self.births["a"], "date": "1992-03-19", "time": "09:17"}}
        with patch.dict("os.environ", config):
            with self.post_admin(self.token, births) as response:
                data = json.load(response)
            self.assertIn("a.hour.stem", data["facts"])
            self.assertNotIn("b.hour.stem", data["facts"])
            self.assertNotEqual(data["charts"]["a"]["pillars"]["day"], "癸巳")
            births["a"]["date"] = "1992-02-30"
            with self.assertRaises(HTTPError) as error:
                self.post_admin(self.token, births)
            self.assertEqual(error.exception.code, 400)

    @patch("rs_gpt.urlopen")
    def test_admin_preview_with_live_disabled_validates_names(self, provider):
        config = {"RS_GPT_ADMIN_TOKEN": self.token, "RS_GPT_LIVE": "0"}
        data = {"mode": "preview", "a": {"name": "민준", "date": "1992-03-18"},
                "b": {"name": "서연", "date": "1992-04-30", "time": "09:17"}}
        with patch.dict("os.environ", config):
            with self.post_admin(self.token, data) as response:
                result = json.load(response)
            self.assertEqual(result["names"], {"a": "민준", "b": "서연"})
            self.assertIsNone(result["charts"]["a"]["pillars"]["hour"])
            self.assertIsNotNone(result["charts"]["b"]["pillars"]["hour"])
            self.assertNotIn("chapters", result)
            example = result
            data["a"] = {"name": "지우", "date": "1985-01-11", "time": "16:00"}
            data["b"] = {"name": "하늘", "date": "1992-04-30", "time": "01:00"}
            with self.post_admin(self.token, data) as response:
                different = json.load(response)
            self.assertEqual(different["names"], {"a": "지우", "b": "하늘"})
            self.assertNotEqual(different["charts"]["a"], example["charts"]["a"])
            self.assertNotEqual(different["facts"]["a.day.stem"], example["facts"]["a.day.stem"])
            self.assertEqual(different["couple"]["id"], "c06")
            self.assertEqual(different["art"], {v: f"/assets/baek_heo_{v}.png" for v in ("title", "plain")})
            for variant in ("title", "plain"):
                with urlopen(self.origin + different["art"][variant], timeout=5) as response:
                    self.assertEqual(response.headers.get_content_type(), "image/png")
                    self.assertTrue(response.read().startswith(b"\x89PNG\r\n\x1a\n"))
            data["a"]["name"] = "<img>"
            with self.assertRaises(HTTPError) as error:
                self.post_admin(self.token, data)
            self.assertEqual(error.exception.code, 400)
        provider.assert_not_called()

    @patch("rs_gpt.urlopen")
    def test_free_preview_only_displays_verified_art_for_selected_identity(self, provider):
        config = {"RS_GPT_ADMIN_TOKEN": self.token, "RS_GPT_LIVE": "0"}
        births = {**self.births, "mode": "preview"}
        with patch.dict("os.environ", config):
            for couple_id, stem in (("c01", "c01"), ("c06", "baek_heo"), ("c11", None)):
                selected = next(c for c in DB if c["id"] == couple_id)
                unrelated_art = {"title": "/assets/baek_heo_title.png", "plain": "/assets/baek_heo_plain.png"}
                ranked = [(0, couple_id, selected)]
                with patch("rs_gpt_server.match_inputs", return_value=(None,) * 5 + (ranked, unrelated_art)):
                    with self.post_admin(self.token, births) as response:
                        result = json.load(response)
                self.assertEqual(result["couple"], {key: selected[key] for key in ("id", "name", "work")})
                expected = {v: f"/assets/{stem}_{v}.png" for v in ("title", "plain")} if stem else None
                self.assertEqual(result["art"], expected)
                self.assertNotIn("chapters", result)
                for path in (expected or {}).values():
                    with urlopen(self.origin + path, timeout=5) as image:
                        self.assertEqual(image.read(), (ROOT / path.lstrip("/")).read_bytes())
            with urlopen(self.origin + "/rs-gpt/admin", timeout=5) as response:
                html = response.read().decode()
                self.assertIn("이 작품의 커플 일러스트는 아직 지원하지 않아요.", html)
                self.assertIn("default-src 'none'", response.headers["Content-Security-Policy"])
                self.assertIn("item.textContent = value", html)
        provider.assert_not_called()

    def test_editorial_sample_meets_live_manuscript_rules(self):
        sample = json.loads((ROOT / "rs_gpt_editorial_sample.json").read_text(encoding="utf-8"))
        payload = birth_payload(
            dict(year=1993, month=7, day=14, hour=10),
            dict(year=1991, month=10, day=22, hour=None),
            {"a": "female", "b": "male"},
        )
        facts = payload["facts"]
        names, couple = sample["names"], sample["couple"]
        manuscript = {"chapters": sample["chapters"]}
        self.assertEqual(validate(manuscript, facts, names, couple)["paragraphs"], 18)
        self.assertEqual(facts["pair.palaces"]["direct_branch_relation_ids"], [])
        self.assertIsNone(payload["charts"]["b"]["pillars"]["hour"])
        self.assertEqual({source["person"] for source in
                          facts["b.삼형.b.year.b.month.b.day"]["sources"]}, {"b"})
        with self.assertRaises(ExperimentError) as error:
            validate(manuscript, facts, names, {"work": "백사전", "name": "백소정·허선"})
        self.assertEqual(error.exception.diagnostic["rule"], "selected_couple_missing")
        with self.assertRaises(ExperimentError):
            validate(manuscript, facts, {**names, "a": "다른이름"}, couple)

    def test_two_cross_palace_perspectives_in_one_sentence(self):
        payload = birth_payload(
            dict(year=1993, month=7, day=14, hour=10),
            dict(year=1991, month=10, day=22, hour=None),
            {"a": "female", "b": "male"},
        )
        facts = payload["facts"]
        refs = ["b.reads.a.palace", "a.reads.b.palace"]
        people = {"윤하님": "a", "도현님": "b"}
        claim = ("도현님에게 윤하님의 배우자궁 중심인 경금은 정관으로, "
                 "윤하님에게 도현님의 기토는 상관으로 읽혀요.")
        check_claims(claim, refs, refs, facts, people, {})
        with self.assertRaises(ExperimentError):
            check_claims(claim.replace("상관으로", "정관으로"), refs, refs, facts, people, {})

    def test_cross_palace_context_does_not_leak_into_plain_stem_reading(self):
        payload = birth_payload(
            dict(year=1993, month=7, day=14, hour=10),
            dict(year=1991, month=10, day=22, hour=None),
            {"a": "female", "b": "male"},
        )
        facts = payload["facts"]
        people = {"윤하님": "a", "도현님": "b"}
        refs = ["b.reads.a.palace", "a.reads.b.palace",
                "pair.a.reads.b", "pair.b.reads.a"]
        # A named counterpart alone must not convert a plain day-stem
        # reading into a palace reading.
        plain = facts["pair.a.reads.b"]["ten_god"]
        claim = ("윤하님의 배우자궁은 관계를 살피는 자리예요. "
                 "도현님에게 윤하님의 배우자궁 중심인 경금은 정관이에요. "
                 f"윤하님에게 도현님의 일간 을목은 {plain}이에요.")
        check_claims(claim, refs, refs, facts, people, {})
        incorrect = "비견" if plain != "비견" else "정관"
        with self.assertRaises(ExperimentError):
            check_claims(claim.replace(f"을목은 {plain}", f"을목은 {incorrect}"),
                         refs, refs, facts, people, {})

    def test_editorial_guardrails_reject_shallow_or_unsupported_text(self):
        sample = (ROOT / "rs_gpt_editorial_sample.json").read_text(encoding="utf-8")
        facts = birth_payload(
            dict(year=1993, month=7, day=14, hour=10),
            dict(year=1991, month=10, day=22, hour=None),
            {},
        )["facts"]
        for chapter, paragraph, find, replace, rule in (
            (0, 0, None, None, "paragraph_count"),
            (0, 0, "사주에서 상관은", "첫 번째 추가 문장이에요. 두 번째 추가 문장이에요. 사주에서 상관은", "sentence_count"),
            (1, 0, "두 사람의 일간은", "배우자궁의 지장간과 일간은", "technical_term_density"),
            (1, 5, "丙辛合", "乙庚合", "symbolic_relation_mismatch"),
            (1, 6, "巳酉丑) 삼합", "申酉丑) 삼합", "symbolic_relation_mismatch"),
            (1, 1, "충이 없어요", "충이 있어요", "scoped_fact_mismatch"),
            (2, 4, "기약해요.", "기약해요. 헤어지는 순간이에요. 서로를 기억하기로 해요.",
             "selected_couple_length"),
        ):
            with self.subTest(rule=rule, chapter=chapter, paragraph=paragraph):
                data = json.loads(sample)
                paragraphs = data["chapters"][chapter]["paragraphs"]
                if find is None:
                    paragraphs.pop()
                else:
                    self.assertIn(find, paragraphs[paragraph]["text"])
                    paragraphs[paragraph]["text"] = paragraphs[paragraph]["text"].replace(find, replace)
                with self.assertRaises(ExperimentError) as error:
                    validate({"chapters": data["chapters"]}, facts, data["names"], data["couple"])
                self.assertEqual(error.exception.diagnostic["rule"], rule)

    def test_missing_ledger_does_not_reset_allowance(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "missing.sqlite"
            with patch.dict("os.environ", {"RS_GPT_LOCAL_LEDGER": str(path)}):
                with self.assertRaises(ExperimentError) as error, local_budget(343_000):
                    self.fail("Budget must fail closed")
            self.assertEqual(error.exception.code, "budget_store")
            self.assertFalse(path.exists())

    def test_rejects_unknown_reference_and_uncited_interaction(self):
        facts, _ = fixed_case()
        for ref, added_text in (("a.hour.stem", ""), ("a.day.stem", " 육충이 확인됩니다.")):
            sample = json.loads((ROOT / "rs_gpt_mock.json").read_text(encoding="utf-8"))["sol-61"]
            paragraph = sample["chapters"][0]["paragraphs"][0]
            paragraph["evidence_ids"].append(ref)
            paragraph["text"] += added_text
            with self.assertRaises(ExperimentError) as error:
                validate(sample, facts["facts"])
            self.assertEqual(error.exception.code, "grounding")
            self.assertEqual(error.exception.diagnostic["category"], "evidence")
            self.assertEqual(error.exception.diagnostic["rule"],
                             "invalid_evidence_ids" if ref == "a.hour.stem" else "uncited_technical_term")

    def test_grounding_variants_and_wrong_attributions(self):
        payload, _ = fixed_case()
        facts = payload["facts"]
        cases = [
            ("둘째의 연간은 임수이며 칠살로 읽습니다.", "b.year.stem", None),
            ("둘째의 연간은 임(壬)이며 칠살(편관)로 읽습니다.", "b.year.stem", None),
            ("둘째의 연간은 壬입니다. 이 자리의 십성은 편 관입니다.", "b.year.stem", None),
            ("첫째의 일지와 둘째의 연지입니다. 이 두 자리에는 육 합이 있습니다.",
             "pair.육합.a.day.b.year", None),
            ("두 사람의 말투와는 상관이 없습니다. 생활 속에서 찾아볼 만한 차이입니다.",
             "a.day.stem", None),
            ("첫째의 연간은 칠살에 해당합니다.", "b.year.stem", "scoped_fact_mismatch"),
            ("둘째의 월간은 칠살에 해당합니다.", "b.year.stem", "scoped_fact_mismatch"),
            ("둘째의 연간은 병화입니다.", "b.year.stem", "pillar_symbol_mismatch"),
            ("둘째의 연간은 임(丙)입니다.", "b.year.stem", "pillar_symbol_mismatch"),
            ("둘째의 배우자궁은 사(巳)입니다.", "a.palace", "pillar_symbol_mismatch"),
            ("첫째의 시주는 계사입니다.", "a.day.stem", "unresolved_pillar_claim"),
            ("둘째의 시주는 확인되지 않았습니다.", "b.coverage", None),
            ("둘째의 시주 미상. 확인된 세 기둥을 바탕으로 읽어요.", "b.coverage", None),
            ("둘째의 시주는 미상이라 계사로 보았습니다.", "b.coverage", "unresolved_pillar_claim"),
            ("둘째의 시주는 확인되지 않았으므로, 이 설명은 확인된 세 기둥을 바탕으로 한 해석입니다.",
             "b.coverage", None),
            ("둘째의 시주는 확인되지 않았으므로 추정한 시주는 계사입니다.",
             "b.coverage", "unresolved_pillar_claim"),
            ("둘째의 시주는 미상입니다. 둘째의 시지는 巳입니다.",
             "b.coverage", "unresolved_pillar_claim"),
            ("둘째의 일지와 첫째의 연지입니다. 이 두 자리에는 육합이 있습니다.",
             "pair.육합.a.day.b.year", "scoped_fact_mismatch"),
            ("둘째에게 첫째의 일간은 정재입니다.", "pair.a.reads.b", "scoped_fact_mismatch"),
        ]
        for claim, ref, rule in cases:
            with self.subTest(claim=claim):
                sample = json.loads((ROOT / "rs_gpt_mock.json").read_text(encoding="utf-8"))["sol-61"]
                first, second = sample["chapters"][0]["paragraphs"]
                first.update(text=claim + " 가까운 관계를 읽을 때 참고하는 자리입니다.",
                             evidence_ids=["a.day.stem"])
                second.update(text="이 문단의 근거는 앞 문장에서 살핀 기둥과 관련이 있습니다.",
                              evidence_ids=[ref])
                if rule:
                    with self.assertRaises(ExperimentError) as error:
                        validate(sample, facts)
                    self.assertEqual(error.exception.diagnostic["rule"], rule)
                else:
                    self.assertEqual(validate(sample, facts)["paragraphs"], 7)

    @patch("rs_gpt_server.run_report")
    def test_editorial_sample_requires_admin_and_stays_offline(self, report):
        address = self.origin + EDITORIAL_SAMPLE_API
        with patch.dict("os.environ", {"RS_GPT_ADMIN_TOKEN": self.token, "RS_GPT_LIVE": "0"}):
            with self.assertRaises(HTTPError) as denied:
                urlopen(address, timeout=5)
            self.assertEqual(denied.exception.code, 403)
            with urlopen(Request(address, headers={"Authorization": f"Bearer {self.token}"}),
                         timeout=5) as response:
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                sample = json.load(response)
        report.assert_not_called()
        self.assertEqual(sample["names"], {"a": "윤하", "b": "도현"})
        self.assertEqual(sample["charts"]["a"]["pillars"]["hour"], "癸巳")
        self.assertIsNone(sample["charts"]["b"]["pillars"]["hour"])
        self.assertEqual(sample["symbols"]["丙"]["element_name"], "화")
        self.assertEqual(len(sample["chapters"]), 3)
        lengths = [sum(len(p.get("text", "")) for p in chapter["paragraphs"])
                   for chapter in sample["chapters"]]
        self.assertEqual(lengths[1], max(lengths))
        for chapter in sample["chapters"]:
            self.assertEqual(sum(p["emphasize_lead"] for p in chapter["paragraphs"]), 1)
            for paragraph in chapter["paragraphs"]:
                self.assertIn(len(paragraph["text"].split(". ")), range(2, 5))

    def test_palace_main_stems_are_read_from_both_day_masters(self):
        payload = birth_payload(
            dict(year=1993, month=7, day=14, hour=10),
            dict(year=1991, month=10, day=22, hour=None),
            {"a": "female", "b": "male"},
        )
        facts = payload["facts"]
        people = {"윤하님": "a", "도현님": "b"}
        for owner, viewer, branch, stem, cross in (
            ("a", "b", "申", "庚", "정관"), ("b", "a", "丑", "己", "상관")
        ):
            palace = facts[f"{owner}.palace"]
            self.assertEqual((palace["branch"], palace["principal_stem"], palace["ten_god"]),
                             (branch, stem, "편재"))
            cross_ref = f"{viewer}.reads.{owner}.palace"
            self.assertEqual(facts[cross_ref]["ten_god"], cross)
            names = {owner: name for name, owner in people.items()}
            claim = f"{names[viewer]}에게 {names[owner]}의 일지 본기 {stem}은 {cross}입니다."
            check_claims(claim, [cross_ref], [cross_ref], facts, people, {})
            with self.assertRaises(ExperimentError):
                check_claims(claim.replace(cross, "편재"), [cross_ref], [cross_ref], facts, people, {})
            with self.assertRaises(ExperimentError):
                check_claims(claim.replace(stem, "甲"), [cross_ref], [cross_ref], facts, people, {})

    def test_diagnostic_timer_deletes_without_a_read(self):
        diagnostic = GroundingDiagnostic()
        with patch("rs_gpt_server.DIAGNOSTIC_TTL", 0.02):
            diagnostic.capture({"original": "first"})
            diagnostic.capture({"original": "last"})
            timer = diagnostic.timer
        if timer is not None:
            timer.join(timeout=1)
        self.assertIsNone(diagnostic.record)

    @patch("rs_gpt.request_openai", return_value={"status": "incomplete"})
    def test_reports_incomplete_without_returning_prose(self, request):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "mock-transport-key"}):
            with self.assertRaises(ExperimentError) as error:
                run_report("sol-61", "live", live_enabled=True)
        self.assertEqual(error.exception.code, "incomplete")
        self.assertIsInstance(error.exception.metrics["latency_ms"], int)
