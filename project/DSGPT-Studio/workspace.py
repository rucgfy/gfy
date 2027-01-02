"""Explicit text-file scope, independent checks and conflict-checked publish."""

import json, difflib, os, re, shutil, uuid
from pathlib import Path, PureWindowsPath
import providers as p

SUFFIXES = set(
    ".py .js .mjs .cjs .ts .tsx .jsx .vue .css .html .htm .json .md .txt .sql .rs .go .c .h .cpp .hpp .java .cs .rb .toml .yaml .yml .xml .svg .sh .ps1 .kt .swift .lua .r .scss .svelte .dart .php .tex .csv".split()
)


def safe(root, name):
    if (
        not isinstance(name, str)
        or not name
        or len(name) > 180
        or "\\" in name
        or PureWindowsPath(name).anchor
    ):
        raise ValueError("需要项目内的相对路径，请使用 / 分隔")
    path = root
    for part in name.split("/"):
        if (
            part.startswith(".")
            or part.strip(" .") != part
            or not part
            or re.search(r'[:*?"<>|\x00-\x1f]', part)
            or os.path.isreserved(part)
            or part.casefold() in ("node_modules", "__pycache__", "venv")
        ):
            raise ValueError("路径不可用 · " + name)
        path = path / part
        if path.is_symlink() or path.is_junction():
            raise ValueError("不支持链接 · " + name)
    if path.suffix.lower() not in SUFFIXES or re.search(
        r"(?i)(credential|password|secret|api[_-]?key|id_rsa|^auth\.json)", path.name
    ):
        raise ValueError("非受支持的文本文件或疑似敏感文件 · " + name)
    if not path.resolve().is_relative_to(root) or path.resolve().is_relative_to(p.DATA):
        raise ValueError("文件超出项目范围")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("不支持目录或硬链接")
    return path


def checktext(t):
    if not isinstance(t, str) or "\x00" in t or len(t.encode()) > 64000:
        raise ValueError("文件应为 64 KB 以内的 UTF-8 文本")
    if p.clean(t) != t or "-----BEGIN PRIVATE KEY" in t:
        raise ValueError("检测到疑似凭据，请移除敏感信息后再试")


def snapshot(root, names):
    result = {}
    for n in names:
        f = safe(root, n)
        if f.exists():
            if f.stat().st_size > 64000:
                raise ValueError(n + " 超过 64 KB")
            result[n] = f.read_bytes().decode("utf-8")
            checktext(result[n])
        else:
            result[n] = None
    return result


def prepare(j):
    root = Path(j["root"])
    if not root.is_absolute() or not root.is_dir() or str(root).startswith("\\\\"):
        raise ValueError("请选择本地已有项目目录")
    root = root.resolve()
    if root == Path(root.anchor) or root.is_relative_to(p.DATA):
        raise ValueError("请选择实际项目目录")
    names = j["paths"]
    if not 1 <= len(names) <= 16 or len(set(n.casefold() for n in names)) != len(names):
        raise ValueError("请指定 1–16 个不重复文件")
    base = snapshot(root, names)
    if sum(len(x or "") for x in base.values()) > 60000:
        raise ValueError("选中文本超过 6 万字符，请拆分任务")
    if j["unit"] and not any(testfile(n) and v for n, v in base.items()):
        raise ValueError("请添加已有的 test_*.py 文件")
    checktext(j["goal"])
    j.update(
        root=str(root),
        base=base,
        files={},
        diff="",
        feedback="",
        round=0,
        session="",
        plan=None,
    )


def testfile(n):
    return Path(n).match("test_*.py")


def accept(j, changes):
    for n, t in changes.items():
        if n not in j["base"] or (j["unit"] and testfile(n)):
            raise ValueError("DeepSeek 试图修改范围外或受保护的文件 · " + n)
        checktext(t)
        if not t.strip():
            raise ValueError("拒绝清空文件 · " + n)
    merged = {**j["files"], **changes}
    for n, t in list(merged.items()):
        old = j["base"][n]
        if old and "\r\n" in old:
            t = t.replace("\r\n", "\n").replace("\n", "\r\n")
        if old and old.startswith("\ufeff") and not t.startswith("\ufeff"):
            t = "\ufeff" + t
        merged[n] = t
    j["files"] = {n: t for n, t in merged.items() if j["base"][n] != t}
    j["diff"] = "".join(
        "".join(
            line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
            for line in difflib.unified_diff(
                (j["base"][n] or "").splitlines(True),
                t.splitlines(True),
                fromfile="a/" + n,
                tofile="b/" + n,
            )
        )
        for n, t in j["files"].items()
    )


def verify(j, stop):
    j["test_result"] = None
    if not j["files"]:
        return False, "未产生任何文件变更"
    report = []
    folder = p.DATA / "checks" / j["id"] / uuid.uuid4().hex
    for name, text in {**j["base"], **j["files"]}.items():
        if text is None:
            continue
        f = folder / name
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_bytes(text.encode())
        if name not in j["files"]:
            continue
        try:
            ext = f.suffix.lower()
            if ext == ".py":
                compile(text.lstrip("\ufeff"), name, "exec")
            elif ext == ".json":
                json.loads(text.lstrip("\ufeff"))
            elif ext in (".js", ".mjs", ".cjs") and shutil.which("node"):
                rc, _, err = p.run(
                    [shutil.which("node"), "--check", f], "", stop, folder, timeout=20
                )
                if rc:
                    raise ValueError(err[:700])
            else:
                report.append(name + " · 仅范围与文本检查")
                continue
            report.append(name + " · 语法通过")
        except (ValueError, SyntaxError) as e:
            return False, name + " · " + p.clean(e)
    if j["unit"]:
        # Only explicitly selected, immutable tests. Run in Codex's restricted Windows sandbox.
        script = (Path(__file__).parent / "suite_runner.py").read_text(encoding="utf8")
        selected = [n for n, t in j["base"].items() if t is not None and testfile(n)]
        target = next(iter(j["files"])) if len(j["files"]) == 1 else None
        if j.get("review_mode") != "on_demand":
            target = None
        rc, out, err = p.run(
            [
                p.CODEX,
                "sandbox",
                "-c",
                'sandbox_mode="read-only"',
                p.PYTHON,
                "-I",
                "-B",
                "-X",
                "utf8",
                "-c",
                script,
            ],
            json.dumps({"tests": selected, "target": target}),
            stop,
            folder,
            timeout=45,
        )
        output, marker, raw = out.rpartition("\nDSGPT_RESULT ")
        try:
            result = json.loads(raw) if marker else None
        except ValueError:
            result = None
        report.append(
            "unittest · 退出码 " + str(rc) + "\n" + p.clean(output + err)[-2100:]
        )
        if not (
            isinstance(result, dict)
            and type(result.get("count")) is int
            and result["count"] > 0
            and type(result.get("passed")) is bool
            and type(result.get("called")) is bool
            and all(
                type(result.get(k)) is int and result[k] >= 0
                for k in ("skipped", "expected_failures")
            )
        ):
            return False, "\n".join(
                report + ["缺少有效的测试结果，请检查测试文件与沙箱环境"]
            )
        j["test_result"] = result
        if rc or not result.get("passed"):
            return False, "\n".join(report)
    return True, "\n".join(report)


def publish(j):
    if j["state"] != "ready" or not j["files"]:
        raise ValueError("尚未通过验收")
    root = Path(j["root"])
    if root.resolve() != root or snapshot(root, j["paths"]) != j["base"]:
        raise ValueError("原文件已变化，已阻止覆盖。请复制为新任务重新审查")
    backup = p.DATA / "backups" / j["id"]
    for name in j["files"]:
        if j["base"][name] is not None:
            dest = backup / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(j["base"][name].encode())
    for name, text in j["files"].items():
        path = safe(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if snapshot(root, [name])[name] != j["base"][name]:
            raise ValueError("写入中检测到文件变化，已停止 · " + name)
        if j["base"][name] is None:
            with path.open("xb") as f:
                f.write(text.encode())
        else:
            part = path.with_name(".dsgpt-" + uuid.uuid4().hex + ".tmp")
            with part.open("xb") as f:
                f.write(text.encode())
            os.replace(part, path)
