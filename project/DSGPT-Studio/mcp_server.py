"""DSGPT local MCP server (stdio / JSON-RPC). Approval and publishing stay in Studio."""

import json, sys
import studio as s


def tool(name, description, properties, required):
    return dict(
        name=name,
        description=description,
        annotations=dict(
            readOnlyHint=name in ("dsgpt_status", "dsgpt_list"),
            openWorldHint=False,
            destructiveHint=False,
        ),
        inputSchema=dict(
            type="object",
            properties=properties,
            required=required,
            additionalProperties=False,
        ),
    )


STR = {"type": "string"}
ID = {"id": STR}
TOOLS = [
    tool(
        "dsgpt_dispatch",
        "创建 DeepSeek 协作草稿。指定本机绝对项目目录和允许的相对文件清单，须由用户在 DSGPT Studio 确认后才能发送文件并开始。不会直接写项目。",
        dict(
            root=STR,
            goal=STR,
            paths=dict(type="array", items=STR),
            unit={"type": "boolean"},
            route={"type": "string", "enum": list(s.p.ROUTES)},
            review_mode={
                "type": "string",
                "enum": list(s.REVIEW_MODES),
                "description": "默认 always 每轮复审。on_demand 仅在首轮单文件变更且满足受保护测试条件时跳过复审。",
            },
        ),
        ["goal", "root", "paths"],
    ),
    tool("dsgpt_list", "列出最近任务与状态。", {}, []),
    tool(
        "dsgpt_status",
        "查询规划、验收、用量及审查结论。仅在需要时设 include_diff 为 true 返回差异。",
        {**ID, "include_diff": {"type": "boolean"}},
        ["id"],
    ),
    tool(
        "dsgpt_guide",
        "向桌面提交进一步指导建议。用户在桌面确认后可用于下一轮。",
        {**ID, "note": STR},
        ["id", "note"],
    ),
    tool("dsgpt_pause", "请求暂停正在执行的任务，保留检查点。", ID, ["id"]),
]


def call(name, a):
    if name == "dsgpt_list":
        return s.jobs()[:25]
    if name == "dsgpt_dispatch":
        j = s.draft(a, "Codex MCP")
        return {
            "id": j["id"],
            "state": "draft",
            "next": "请在 DSGPT Studio 打开草稿并确认范围。",
        }
    j = s.read(a["id"])
    if name == "dsgpt_status":
        r = {
            k: j[k]
            for k in (
                "id",
                "state",
                "goal",
                "plan",
                "feedback",
                "checks",
                "tokens",
                "codex",
                "cost",
                "round",
            )
        }
        r["recent"] = j["logs"][-4:]
        if not j.get("trial"):
            r["review_mode"] = j.get("review_mode", "always")
            for name in ("review_state", "review_reason", "stages", "test_result"):
                r[name] = j.get(name)
        if a.get("include_diff") is True:
            r["diff"] = j["diff"][:24000]
        return r
    if name == "dsgpt_guide":
        s.suggest(j["id"], a["note"])
        return "已发送至桌面，等待用户采纳。"
    if name == "dsgpt_pause":
        if j["state"] not in s.RUNNING:
            return "该任务未在执行"
        s.suggest(j["id"], "Codex 请求暂停", True)
        return "已请求暂停"
    raise ValueError("工具不存在")


def respond(req):
    if "id" not in req:
        return
    msg = {"jsonrpc": "2.0", "id": req["id"]}
    method = req.get("method")
    params = req.get("params", {})
    if method == "initialize":
        ver = params.get("protocolVersion")
        if ver not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            ver = "2025-06-18"
        result = dict(
            protocolVersion=ver,
            capabilities={"tools": {"listChanged": False}},
            serverInfo={"name": "dsgpt-studio", "version": s.VERSION},
        )
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            value = call(params["name"], params.get("arguments", {}))
            result = dict(
                content=[dict(type="text", text=json.dumps(value, ensure_ascii=False))]
            )
        except Exception as exc:
            result = dict(
                isError=True, content=[dict(type="text", text=s.p.clean(exc))]
            )
    else:
        return dict(**msg, error={"code": -32601, "message": "Method not found"})
    return dict(**msg, result=result)


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        try:
            response = respond(json.loads(line))
        except Exception:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid request"},
            }
        if response:
            print(json.dumps(response), flush=True)
