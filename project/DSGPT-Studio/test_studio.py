"""Offline tests. Each run owns a new directory. No user folders, no file deletion."""

import json, sys, unittest, uuid, subprocess, time, threading, http.client
from unittest.mock import patch
from pathlib import Path
import providers as p, workspace as w, studio as s, mcp_server as m, desktop as ui


class TestStudio(unittest.TestCase):
    def setUp(self):
        self.bucket = p.ROOT / ".local" / "qa" / uuid.uuid4().hex
        self.root = self.bucket / "repo"
        self.root.mkdir(parents=True)
        self.f = self.root / "mod.py"
        self.f.write_bytes(b"x=0\r\n")
        self.cfg = dict(goal="set x to 1", root=str(self.root), paths=["mod.py"])
        a = patch.object(p, "DATA", self.bucket / "work")
        a.start()
        self.addCleanup(a.stop)

    def test_allowlist(self):
        for n in (
            "../file.py",
            "C:/evil.py",
            "a\\b.py",
            "x.py:alt",
            ".env",
            "secrets.json",
            "CON.py",
            "/outside.py",
            "a/./b.py",
            "x.exe",
            "node_modules/a.js",
        ):
            with self.subTest(n=n), self.assertRaises(ValueError):
                w.safe(self.root, n)

    def test_do_not_clear(self):
        j = s.draft(self.cfg)
        w.prepare(j)
        with self.assertRaises(ValueError):
            w.accept(j, {"mod.py": ""})
        with self.assertRaises(ValueError):
            w.accept(j, {"outside.py": "x=2"})

    def test_protect(self):
        (self.root / "test_mod.py").write_text("x=0")
        j = s.draft(dict(self.cfg, unit=True, paths=["test_mod.py", "mod.py"]))
        w.prepare(j)
        with self.assertRaises(ValueError):
            w.accept(j, {"test_mod.py": "x=2"})

    def test_stale(self):
        j = s.draft(self.cfg)
        w.prepare(j)
        w.accept(j, {"mod.py": "x=1\n"})
        self.f.write_text("someone else")
        with self.assertRaises(ValueError):
            w.publish(dict(j, state="ready"))
        self.assertEqual(self.f.read_text(), "someone else")

    def test_apply_new_backup(self):
        j = s.draft(dict(self.cfg, paths=["mod.py", "inner/new.py"]))
        w.prepare(j)
        w.accept(j, {"mod.py": "x=1\n", "inner/new.py": "y=3"})
        with self.assertRaises(ValueError):
            w.publish(j)
        self.assertEqual(self.f.read_bytes(), b"x=0\r\n")
        w.publish(dict(j, state="ready"))
        self.assertEqual(self.f.read_bytes(), b"x=1\r\n")
        self.assertEqual((self.root / "inner/new.py").read_text(), "y=3")
        self.assertEqual(
            (p.DATA / "backups" / j["id"] / "mod.py").read_bytes(), b"x=0\r\n"
        )

    def runfake(self, results, **options):
        res = iter(results)

        def model(_, route, sid, stop, track):
            track(dict(inputTokens=500, outputTokens=50, totalTokens=550))
            return json.dumps({"files": {"mod.py": next(res)}}), "session-" + "0" * 36

        def codex(prompt, stage, stop):
            return (
                (
                    {"plan": "p", "criteria": ["a"]}
                    if stage == "plan"
                    else {"decision": "pass", "feedback": "OK"}
                ),
                99,
            )

        with patch.object(p, "codex", codex), patch.object(p, "deepseek", model):
            j = s.draft(dict(self.cfg, **options))
            s.action(j["id"], "start")
            for _ in range(80):
                if not s.active:
                    break
                time.sleep(0.05)
            return s.read(j["id"])

    def test_auto_retry(self):
        j = self.runfake(["bad:", "x=1"])
        self.assertEqual((j["state"], j["round"]), ("ready", 2))
        preview = ui.handle(dict(op="get", id=j["id"]))
        self.assertEqual(preview["changes"], [{"path": "mod.py", "new": False}])
        self.assertNotIn("base", preview)
        self.assertNotIn("files", preview)
        self.assertEqual(self.f.read_text(), "x=0\n")
        ui.handle(dict(op="apply", id=j["id"]))
        self.assertEqual(self.f.read_text(), "x=1")

    def test_hard_gate(self):
        j = self.runfake(["bad:"], retries=0)
        self.assertEqual(j["state"], "paused")
        self.assertIn("未通过", j["feedback"])
        with self.assertRaises(ValueError):
            s.action(j["id"], "apply")

    def test_cancel(self):
        j = s.draft(self.cfg)
        s.action(j["id"], "cancel")
        with self.assertRaises(ValueError):
            s.action(j["id"], "start")
        self.assertEqual(self.f.read_text(), "x=0\n")

    def test_mcp(self):
        j = m.call("dsgpt_dispatch", self.cfg)
        self.assertEqual(j["state"], "draft")
        self.assertFalse("base" in s.read(j["id"]))
        m.call("dsgpt_guide", dict(id=j["id"], note="note"))
        self.assertEqual(s.inbox(j["id"]), ["note"])
        self.assertEqual(m.call("dsgpt_status", {"id": j["id"]})["state"], "draft")
        self.assertEqual(ui.handle(dict(op="get", id=j["id"]))["origin"], "Codex MCP")
        self.assertEqual(self.f.read_text(), "x=0\n")

    def test_stdio(self):
        q = [
            dict(jsonrpc="2.0", method=x, id=i)
            for i, x in enumerate(["initialize", "tools/list", "ping"])
        ]
        r = subprocess.run(
            [sys.executable, "mcp_server.py"],
            input="\n".join(map(json.dumps, q)),
            text=True,
            capture_output=True,
            check=True,
        )
        responses = list(map(json.loads, r.stdout.splitlines()))
        self.assertEqual(len(responses[1]["result"]["tools"]), 5)
        self.assertEqual(responses[2]["result"], {})

    def test_bad_status(self):
        with patch.object(
            p,
            "run",
            return_value=(0, '{"type":"final","reason":{"kind":"error"}}', "no key"),
        ):
            with self.assertRaises(RuntimeError):
                p.deepseek("x", "账号 Flash", "", lambda: False, lambda x: None)

    def test_stop_and_restore(self):
        j = s.draft(self.cfg)
        s.save(j, "acting")
        m.call("dsgpt_pause", dict(id=j["id"]))
        self.assertTrue(s.wants_stop(j["id"]))
        s.recover()
        self.assertEqual(s.read(j["id"])["state"], "paused")

    def test_cost(self):
        j = self.runfake(["bad:", "bad:", "bad:", "x=2"], route="账号 Pro", budget=0.01)
        self.assertTrue(j["cost"] >= 0.01)
        self.assertEqual((j["state"], j["round"]), ("paused", 2))

    def test_modes_and_legacy_tasks(self):
        with self.assertRaises(ValueError):
            s.draft(dict(self.cfg, review_mode="off"))
        self.assertEqual(s.draft(self.cfg)["review_mode"], "always")
        ref = m.call("dsgpt_dispatch", dict(self.cfg, review_mode="on_demand"))
        self.assertEqual(m.call("dsgpt_status", ref)["review_mode"], "on_demand")
        self.assertTrue(s.review_required({"round": 1}, True, "")[0])

    def test_stage_totals_and_defaults(self):
        j = self.runfake(["bad:", "x=3"])
        rows = j["stages"]
        self.assertEqual(
            [r["phase"] for r in rows],
            ["plan", "implement", "check", "review", "implement", "check", "review"],
        )
        self.assertEqual(rows[2]["result"], "未通过")
        self.assertEqual(rows[3]["result"], "需返工")
        for key in ("tokens", "codex", "cost"):
            self.assertAlmostEqual(sum(r[key] for r in rows), j[key])
        self.assertEqual(j["review_state"], "pass")
        self.assertTrue(all(r["seconds"] >= 0 for r in rows))
        with self.assertRaises(ValueError):
            s.action(j["id"], "review")

    def test_without_tests_review_is_required(self):
        j = self.runfake(["x=1"], review_mode="on_demand")
        self.assertEqual(j["review_state"], "pass")
        self.assertEqual(j["codex"], 198)
        self.assertIn("单元测试", j["review_reason"])

    def test_conditional_review_rules(self):
        sample = dict(
            files={"mod.py": "a"},
            base={"mod.py": "b"},
            unit=True,
            round=1,
            review_mode="on_demand",
            test_result=dict(
                count=2, skipped=0, expected_failures=0, passed=True, called=True
            ),
        )
        self.assertFalse(s.review_required(sample, True, "")[0])
        self.assertTrue(s.review_required(sample, False, "")[0])
        self.assertTrue(s.review_required(sample, True, "question")[0])
        for change in (
            dict(files={}),
            dict(files={"a.py": "1", "b.py": "2"}),
            dict(base={"mod.py": None}),
            dict(files={"a.js": "1"}),
            dict(round=2),
            dict(review_mode="always"),
            dict(unit=False),
            dict(test_result=None),
        ):
            with self.subTest(change=change):
                self.assertTrue(s.review_required({**sample, **change}, True, "")[0])
        for change in (
            dict(skipped=1),
            dict(count=0),
            dict(expected_failures=1),
            dict(passed=False),
            dict(called=False),
        ):
            j = dict(sample, test_result={**sample["test_result"], **change})
            self.assertTrue(s.review_required(j, True, "")[0])

    def fixture_runner(self, args, prompt, stop, folder, timeout):
        # Only run fixed test fixtures from this file, never live model outputs.
        self.assertEqual(args[1], "sandbox")
        self.assertIn('sandbox_mode="read-only"', args)
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", args[-1]],
            cwd=folder,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf8",
            timeout=timeout,
        )
        return r.returncode, r.stdout, r.stderr

    def checked_task(self, extra="", question="", mode="on_demand"):
        test = self.root / "test_mod.py"
        test.write_text(
            "import unittest, mod\nclass Tests(unittest.TestCase):\n"
            " def test_value(self): self.assertEqual(mod.value(), 1)\n" + extra
        )

        cfg = dict(
            self.cfg,
            unit=True,
            review_mode=mode,
            retries=0,
            paths=["mod.py", "test_mod.py"],
        )
        text = json.dumps(
            dict(files={"mod.py": "def value(): return 1"}, question=question)
        )

        def model(prompt, route, session, stop, track):
            track(dict(totalTokens=20, outputTokens=20))
            return text, "session"

        def codex(prompt, stage, stop):
            if stage == "plan":
                return dict(plan="plan", criteria=["ok"]), 9
            return dict(decision="pass", feedback="ok"), 13

        with (
            patch.object(p, "run", self.fixture_runner),
            patch.object(p, "codex", codex),
            patch.object(p, "deepseek", model),
        ):
            j = s.draft(cfg)
            s.action(j["id"], "start")
            return self.wait_job(j["id"])

    def wait_job(self, job_id):
        for _ in range(150):
            if job_id not in s.active:
                return s.read(job_id)
            time.sleep(0.03)
        self.fail("Worker still running")

    def test_skip_and_manual_review(self):
        j = self.checked_task()
        self.assertEqual(
            (j["state"], j["review_state"]), ("ready", "skipped"), j["logs"]
        )
        self.assertEqual(j["codex"], 9)
        self.assertTrue(j["test_result"]["called"])
        self.assertEqual(self.f.read_bytes(), b"x=0\r\n")
        with (
            patch.object(
                p, "codex", return_value=({"decision": "pass", "feedback": "OK"}, 13)
            ) as cx,
            patch.object(p, "deepseek") as ds,
        ):
            ui.handle({"op": "review", "id": j["id"]})
            result = self.wait_job(j["id"])
            ds.assert_not_called()
            cx.assert_called_once()
            self.assertEqual(cx.call_args.args[1], "review")
        self.assertEqual(result["diff"], j["diff"])
        self.assertEqual(result["round"], 1)
        self.assertEqual(result["codex"], 22)
        self.assertEqual(result["review_state"], "pass")
        self.assertEqual(self.f.read_bytes(), b"x=0\r\n")
        with self.assertRaises(ValueError):
            s.action(j["id"], "review")

    def test_manual_revision_no_implicit_retry(self):
        j = self.checked_task()
        with (
            patch.object(
                p, "codex", return_value=({"decision": "revise", "feedback": "fix"}, 5)
            ),
            patch.object(p, "deepseek") as ds,
        ):
            s.action(j["id"], "review")
            result = self.wait_job(j["id"])
            self.assertEqual(result["state"], "paused")
            self.assertEqual(result["review_state"], "revise")
            with self.assertRaises(ValueError):
                s.action(j["id"], "apply")
            ds.assert_not_called()

    def test_manual_review_blocks_stale(self):
        j = self.checked_task()
        self.f.write_text("x=8")
        with self.assertRaises(ValueError):
            s.action(j["id"], "review")
        with self.assertRaises(ValueError):
            s.action(j["id"], "apply")

    def test_ask_or_skipped_case_triggers_review(self):
        j = self.checked_task(question="Please advise")
        self.assertEqual(j["state"], "paused")
        self.assertIn("求助", j["review_reason"])
        j = self.checked_task(" @unittest.skip('later')\n def test_later(self): pass\n")
        self.assertEqual(j["review_state"], "pass")
        self.assertEqual(j["test_result"]["skipped"], 1)
        self.assertIn("跳过", j["review_reason"])
        j = self.checked_task(mode="always")
        self.assertEqual(j["review_state"], "pass")

    def test_unrelated_or_empty_test_cannot_skip_review(self):
        path = self.root / "test_mod.py"
        j = s.draft(
            dict(
                self.cfg,
                paths=["mod.py", "test_mod.py"],
                unit=True,
                review_mode="on_demand",
            )
        )
        for source, valid in [
            ("import mod\n", False),
            (
                "import mod,unittest\nclass T(unittest.TestCase):\n"
                " def test_true(self): self.assertTrue(True)\n",
                True,
            ),
            (
                "import mod,unittest\nclass T(unittest.TestCase):\n"
                " @unittest.skip('later')\n def test_true(self): pass\n",
                False,
            ),
        ]:
            path.write_text(source)
            w.prepare(j)
            w.accept(j, {"mod.py": "def value(): return 1"})
            j["round"] = 1
            with patch.object(p, "run", self.fixture_runner):
                success, _ = w.verify(j, lambda: False)
            self.assertEqual(valid, success)
            self.assertTrue(s.review_required(j, success, "")[0])

    def test_failed_review_is_logged_and_cannot_apply(self):
        j = self.checked_task()
        with patch.object(p, "codex", side_effect=RuntimeError("offline")):
            s.action(j["id"], "review")
            result = self.wait_job(j["id"])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["stages"][-1]["result"], "异常")
        with self.assertRaises(ValueError):
            s.action(j["id"], "apply")

    def test_selected_nested_tests_and_malformed_evidence(self):
        folder = self.root / "tests"
        folder.mkdir()
        (folder / "test_value.py").write_text(
            "import unittest,mod\nclass T(unittest.TestCase):\n"
            " def test_value(self): self.assertEqual(mod.value(), 5)\n"
        )
        (self.root / "testing.py").write_text("raise RuntimeError('not a suite')")
        j = s.draft(
            dict(self.cfg, paths=["mod.py", "tests/test_value.py", "testing.py"],
                 unit=True, review_mode="on_demand")
        )
        w.prepare(j)
        w.accept(j, {"mod.py": "def value(): return 5"})
        j["round"] = 1
        with patch.object(p, "run", self.fixture_runner):
            valid, report = w.verify(j, lambda: False)
        self.assertTrue(valid, report)
        self.assertFalse(s.review_required(j, valid, "")[0])
        for result in ("", "{}", '{"count":-1,"passed":true}', "invalid"):
            reply = (0, "\nDSGPT_RESULT " + result, "Ran 1 test")
            with patch.object(p, "run", return_value=reply):
                valid, _ = w.verify(j, lambda: False)
            self.assertFalse(valid)
            self.assertIsNone(j["test_result"])

    def test_exclusive_server_and_relaunch(self):
        addr = "127.0.0.1"
        with ui.StudioServer((addr, 0), ui.Request) as server:
            port = server.server_port
            host = f"{addr}:{port}"
            with patch.multiple(
                ui, DATA=self.bucket, PORT=port, HOST=host, URL="http://" + host
            ):
                with self.assertRaises(OSError):
                    with ui.StudioServer((addr, port), ui.Request):
                        self.fail("two owners for one port")
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    key = self.bucket / "window.key"
                    key.write_text("Z" * 43, encoding="ascii")
                    self.assertIsNone(ui.running_instance())
                    key.write_text(ui.TOKEN, encoding="ascii")
                    for _ in range(4):
                        owner, token = ui.acquire()
                        self.assertIsNone(owner)
                        self.assertTrue(token == ui.TOKEN)
                    for auth, origin, code in [
                        (token, ui.URL, 200),
                        ("stale", ui.URL, 403),
                        (token, "https://example.org", 403),
                    ]:
                        conn = http.client.HTTPConnection(addr, port, timeout=3)
                        try:
                            conn.request(
                                "POST",
                                "/api",
                                '{"op":"list"}',
                                {"Origin": origin, "X-Studio": auth},
                            )
                            res = conn.getresponse()
                            self.assertEqual(res.status, code)
                            res.read()
                        finally:
                            conn.close()
                finally:
                    server.shutdown()
                    worker.join(3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
