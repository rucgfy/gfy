"""Local UI, single worker owner. No remote assets or general-purpose shell endpoints."""

import hashlib, hmac, http.client, os, re, socket
import sys, subprocess, secrets, json, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import studio as s
from providers import ROOT, DATA, ROUTES, DSH, CODEX, FLAGS, PYTHON

PORT = 38671
HOST = "127.0.0.1:" + str(PORT)
URL = "http://" + HOST
TOKEN = secrets.token_urlsafe(32)
LAST = time.monotonic()


class StudioServer(ThreadingHTTPServer):
    # HTTPServer defaults to SO_REUSEADDR. On Windows this permits two
    # processes to listen on the same address and serve different sessions.
    allow_reuse_address = False
    allow_reuse_port = False

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def proof(token, nonce):
    return (
        hmac.new(
            token.encode("ascii"), ("studio:" + nonce).encode("ascii"), hashlib.sha256
        )
        .hexdigest()
        .encode("ascii")
    )


def running_instance():
    # Never send the window key to a different app occupying the port.
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=0.45)
    try:
        token = (DATA / "window.key").read_text(encoding="ascii")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        nonce = secrets.token_hex(16)
        conn.request("GET", "/instance/" + nonce)
        res = conn.getresponse()
        if res.status == 200 and secrets.compare_digest(
            res.read(65), proof(token, nonce)
        ):
            return token
    except (OSError, UnicodeError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return None


def acquire():
    for _ in range(25):
        try:
            return StudioServer(("127.0.0.1", PORT), Request), TOKEN
        except OSError:
            token = running_instance()
            if token:
                return None, token
            # A concurrent first launch may be between bind() and listen().
            time.sleep(0.12)
    raise RuntimeError(
        "无法独占本机端口 38671。请检查是否有旧版工作台或其他程序占用端口。未更改现有会话。"
    )


def gui(token):
    url = URL + "/#" + token
    edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if edge.exists():
        subprocess.Popen(
            [edge, "--app=" + url, "--no-first-run", "--window-size=1300,880"]
        )
    else:
        webbrowser.open(url)


def picker(folders):
    out = subprocess.run(
        [PYTHON, "-X", "utf8", ROOT / "choose.py", "folder" if folders else "files"],
        capture_output=True,
        creationflags=FLAGS,
        timeout=300,
    )
    if out.returncode:
        raise ValueError("无法打开文件选择器，请手动填写路径")
    return json.loads(out.stdout)


def handle(d):
    global LAST
    LAST = time.monotonic()
    op = d["op"]
    if op == "list":
        return {
            "jobs": s.jobs(),
            "version": s.VERSION,
            "review_modes": s.REVIEW_MODES,
            "example": str(ROOT / "示例项目"),
            "routes": list(ROUTES),
            "codex": Path(CODEX).is_file(),
            "dsh": DSH.is_file(),
        }
    if op == "get":
        j = s.read(d["id"])
        j["inbox"] = s.inbox(j["id"])
        j["changes"] = [
            {"path": name, "new": j["base"][name] is None}
            for name in j["files"]
        ]
        j["backup"] = str(DATA / "backups" / j["id"])
        return {k: v for k, v in j.items() if k not in ("base", "files", "session")}
    if op == "draft":
        return {"id": s.draft(d)["id"]}
    if op in ("folder", "files"):
        return picker(op == "folder")
    if op in ("start", "pause", "cancel", "apply", "review"):
        return {"id": s.action(d["id"], op, d.get("note", ""))["id"]}
    raise ValueError("未知操作")


class Request(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'",
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        global LAST
        if self.headers.get("Host") != HOST:
            return self.send_error(404)
        challenge = re.fullmatch(r"/instance/([0-9a-f]{32})", self.path)
        if challenge:
            LAST = time.monotonic()
            return self.send(proof(TOKEN, challenge[1]), "text/plain")
        assets = {
            "/": ("index.html", "text/html"),
            "/ui.css": ("ui.css", "text/css"),
            "/ui.js": ("ui.js", "text/javascript"),
            "/logo.svg": ("logo.svg", "image/svg+xml"),
        }
        if self.path not in assets:
            return self.send_error(404)
        file, mime = assets[self.path]
        content = (ROOT / "web" / file).read_bytes()
        self.send(content, mime)

    def do_POST(self):
        if (
            self.path != "/api"
            or self.headers.get("Host") != HOST
            or self.headers.get("Origin") != URL
            or not secrets.compare_digest(self.headers.get("X-Studio", ""), TOKEN)
        ):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 48000:
                raise ValueError("请求大小不正确")
            result = {"ok": handle(json.loads(self.rfile.read(size)))}
        except Exception as e:
            result = {"error": s.p.clean(e)}
        self.send(json.dumps(result, ensure_ascii=False).encode(), "application/json")


def main():
    global LAST
    DATA.mkdir(exist_ok=True)
    server, token = acquire()
    if server is None:
        gui(token)
        return
    try:
        s.recover()
        temp = DATA / ("window-" + secrets.token_hex(8) + ".tmp")
        temp.write_text(token, encoding="ascii")
        os.replace(temp, DATA / "window.key")
        gui(token)
        LAST = time.monotonic()
        server.timeout = 2
        while s.active or time.monotonic() - LAST < 180:
            if s.active:
                LAST = time.monotonic()
            server.handle_request()
    finally:
        server.server_close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if sys.stdout is not None:
            raise
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, str(exc), "DSGPT Studio", 16)
