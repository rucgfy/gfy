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
