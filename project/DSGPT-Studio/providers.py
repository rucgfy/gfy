"""Non-interactive, prompt-over-stdin adapters. Never persist raw event streams."""

import json, os, re, subprocess, time, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / ".local"
ROOM = DATA / "room"
PYTHON = (
    Path(sys.executable).with_name("python.exe")
    if os.name == "nt"
    else Path(sys.executable)
)


def codex_path():
    if os.getenv("DSGPT_CODEX_EXE"):
        return os.environ["DSGPT_CODEX_EXE"]
    # Prefer the native binary over an npm shell shim on Windows.
    shim = shutil.which("codex.cmd")
    if shim:
        modules = Path(shim).parent / "node_modules/@openai/codex/node_modules"
        native = next(modules.glob("@openai/codex-win32-x64/vendor/*/bin/codex.exe"), None)
        if native:
            return str(native)
    return shutil.which("codex.exe") or "codex.exe"


def harness_path():
    if os.getenv("DSGPT_HARNESS_DIR"):
        return Path(os.environ["DSGPT_HARNESS_DIR"]).resolve()
    exe = shutil.which("DeepSeek Harness.exe")
    if exe:
        return Path(exe).resolve().parent
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "Programs/DeepSeek Harness"


HARNESS = harness_path()
DSH = HARNESS / "DeepSeek Harness.exe"
CODEX = codex_path()
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ROUTES = {
    "账号 Flash": ("deepseek-account", "deepseek-flash"),
    "账号 Pro": ("deepseek-account", "deepseek-v4-pro"),
    "API Flash": ("deepseek-official", "deepseek-flash"),
    "API Pro": ("deepseek-official", "deepseek-v4-pro"),
}


def clean(s):
    s = re.sub(r"(?i)(?:sk-|bearer\s+|eyJ)[\w.\-+/=]{9,}", "[已遮蔽]", str(s))
    return re.sub(
        r"(?i)((?:password|api_key|token|secret|authorization)\s*[:=]\s*)[^\s,]+",
        r"\1[已遮蔽]",
        s,
    )


def environment():
    return {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in "PATH PATHEXT USERNAME USERPROFILE SYSTEMROOT WINDIR TEMP TMP PROGRAMDATA LOCALAPPDATA APPDATA PROGRAMFILES PROGRAMFILES(X86) COMMONPROGRAMFILES COMSPEC HOMEDRIVE HOMEPATH ALLUSERSPROFILE PROCESSOR_ARCHITECTURE HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY SYSTEMDRIVE NUMBER_OF_PROCESSORS".split()
    }


def run(args, prompt, stop, cwd=ROOM, extra=None, timeout=240):
    cwd.mkdir(exist_ok=True, parents=True)
    p = subprocess.Popen(
        list(map(str, args)),
        cwd=cwd,
        env={**environment(), **(extra or {})},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=FLAGS,
    )
    end = time.monotonic() + timeout
    data = prompt.encode()
    try:
        while True:
            if stop():
                raise InterruptedError("任务已停止")
            if time.monotonic() > end:
                raise TimeoutError("超过单次运行时限，已停止")
            try:
                out, err = p.communicate(data, timeout=0.4)
                return (
                    p.returncode,
                    out.decode("utf8", "replace"),
                    err.decode("utf8", "replace"),
                )
            except subprocess.TimeoutExpired:
                data = None
    finally:
        if p.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    [
                        str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                        "/PID",
                        str(p.pid),
                        "/T",
                        "/F",
                    ],
                    creationflags=FLAGS,
                    capture_output=True,
                )
            if p.poll() is None:
                p.kill()
            p.communicate()


def events(out):
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def codex(prompt, stage, stop):
    args = [
        CODEX,
        "exec",
        "--ephemeral",
        "--skip-git-repo-check",
        "--ignore-user-config",
        "--sandbox",
        "read-only",
        "--json",
        "--output-schema",
        ROOT / (stage + ".json"),
        "-",
    ]
    rc, out, err = run(args, prompt, stop)
    final = None
    usage = None
    for e in events(out):
        typ = e.get("type")
        if typ == "item.completed" and e["item"]["type"] == "agent_message":
            final = e["item"]["text"]
        if typ == "turn.completed":
            usage = e.get("usage", {})
        if typ in ("error", "turn.failed"):
            err = str(e.get("message") or e.get("error"))
    if rc or not final or usage is None:
        raise RuntimeError("Codex 未完成 · " + clean(err)[-420:])
    return json.loads(final), sum(
        usage.get(k, 0) for k in ("input_tokens", "output_tokens")
    )


def deepseek(prompt, route, session, stop, track):
    provider, model = ROUTES[route]
    env = dict(
        DSH_HOME=str(DATA / "harness"),
        DSGPT_PROVIDER=provider,
        DSGPT_MODEL=model,
        DSGPT_CREDENTIAL_PATH=str(Path.home() / ".dsh" / ".credentials.yaml"),
    )
    if route.startswith("API") and os.getenv("DEEPSEEK_API_KEY"):
        env["DEEPSEEK_API_KEY"] = os.environ["DEEPSEEK_API_KEY"]
    # Invoke the bundled launcher directly, never concatenate user text into cmd.exe.
    app = HARNESS
    env["ELECTRON_RUN_AS_NODE"] = "1"
    args = [
        app / "DeepSeek Harness.exe",
        "--expose-internals",
        app
        / "resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js",
        "--profile",
        "headless",
        "--patch",
        ROOT / "harness.yml",
        "--json",
        "--permission-mode",
        "read-only",
        "--approval-policy",
        "never",
    ]
    if session:
        if not re.fullmatch(r"session-[a-f0-9-]{36}", session):
            raise ValueError("会话编号无效")
        args.extend(["--session-id", session])
    rc, out, err = run(args + ["-"], prompt, stop, extra=env)
    last = {}
    for e in events(out):
        if e.get("type") == "status" and e.get("usage"):
            track(e["usage"])
        if e.get("type") == "final":
            last = e
        if e.get("type") == "error":
            err = e.get("message", err)
    reason = last.get("reason") or {}
    if rc or reason.get("kind") != "completed" or not last.get("sessionId"):
        msg = clean((reason.get("error") or {}).get("message") or err)
        if "no API key" in msg or "MISSING_CREDENTIAL" in msg:
            msg = "未找到 API Key。请在 Harness 模型设置中保存官方密钥，或选用账号。"
        raise RuntimeError("DeepSeek 未完成 · " + msg[-420:])
    if session and last["sessionId"] != session:
        raise RuntimeError("DeepSeek 会话发生变化")
    return last["text"].strip(), last["sessionId"]


def parse_files(text):
    text = text.strip()
    fence = chr(96) * 3
    if text.startswith(fence) and text.endswith(fence):
        text = text[3:-3].removeprefix("json").strip()
    ans = json.loads(text)
    if not isinstance(ans, dict) or not isinstance(ans.get("files"), dict):
        raise ValueError("DeepSeek 返回格式不正确，缺少 files 对象")
    return ans
