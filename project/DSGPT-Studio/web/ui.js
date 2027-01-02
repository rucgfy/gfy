"use strict";
const $ = (s) => document.querySelector(s),
  main = $("main");
const esc = (x) =>
  String(x ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const key = location.hash.slice(1) || sessionStorage.getItem("studio") || "";
sessionStorage.setItem("studio", key);
history.replaceState(null, "", "/");
let disconnected = false;
window.addEventListener("hashchange", () => {
  if (/^#[A-Za-z0-9_-]{43}$/.test(location.hash)) location.reload();
});
const states = {
  draft: "待确认",
  planning: "规划中",
  acting: "执行中",
  testing: "检查中",
  reviewing: "审查中",
  paused: "已暂停",
  ready: "待写入",
  failed: "运行异常",
  done: "已完成",
  cancelled: "已取消",
};
const running = ["planning", "acting", "testing", "reviewing"];
let data,
  current = null,
  job,
  tab = "diff",
  stamp = "",
  busy = false,
  timer,
  selection = 0;
const btn = (act, text, cls = "") =>
  '<button data-act="' + act + '" class="' + cls + '">' + text + "</button>";
const card = (inner, cls = "pad") =>
  '<section class="card ' + cls + '">' + inner + "</section>";
const kv = (a, b) =>
  '<div class="kv"><span>' + a + "</span><b>" + esc(b) + "</b></div>";
const tag = (j) =>
  '<span class="tag ' + j.state + '">' + states[j.state] + "</span>";
const toast = (msg) => {
  clearTimeout(timer);
  $("#toast").hidden = false;
  $("#toast").textContent = msg;
  timer = setTimeout(() => ($("#toast").hidden = true), 4800);
};
async function api(op, params = {}) {
  if (disconnected) throw Error("请重新运行 python -X utf8 desktop.py 打开新窗口。");
  let response = await fetch("/api", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Studio": key },
    body: JSON.stringify({ op, ...params }),
  });
  if (response.status === 403) {
    disconnected = true;
    document.title = "DSGPT Studio · 窗口已断开";
    const message =
      "此窗口已与本机工作台断开。请在工作台目录重新运行 python -X utf8 desktop.py 并使用新窗口，无需重新登录模型账号。";
    if (!data)
      main.innerHTML =
        '<div class="notice"><b>需要重新连接工作台</b>' + message + "</div>";
    $("#crumb").textContent = "窗口已断开";
    throw Error(message);
  }
  if (!response.ok)
    throw Error("工作台请求失败（HTTP " + response.status + "）");
  let r = await response.json();
  if (r.error) throw Error(r.error);
  return r.ok;
}
function confirmBox(title, text, yes = "确认") {
  let d = $("dialog");
  d.querySelector("h2").textContent = title;
  d.querySelector("p").textContent = text;
  $("#yes").textContent = yes;
  $("#no").hidden = yes === "知道了";
  d.returnValue = "";
  d.showModal();
  return new Promise((resolve) => {
    d.onclose = () => resolve(d.returnValue === "yes");
    $("#yes").onclick = () => d.close("yes");
    $("#no").onclick = () => d.close();
  });
}
let navKey = "";
function nav() {
  let q = $("#search").value.toLowerCase(),
    rows = data.jobs.filter((j) => j.goal.toLowerCase().includes(q));
  const next = JSON.stringify([rows, current, q]);
  if (navKey === next) return;
  navKey = next;
  $("#count").textContent = rows.length;
  $("nav").innerHTML =
    rows
      .map(
        (j) =>
          '<button data-job="' +
          j.id +
          '" class="' +
          (j.id === current ? "selected" : "") +
          '"><span>' +
          esc(j.goal) +
          "</span><div>" +
          esc(j.origin) +
          "<span>" +
          states[j.state] +
          "</span></div></button>",
      )
      .join("") || '<p class="empty">暂无任务</p>';
}
async function refresh(first = false) {
  data = await api("list");
  $("#codex").innerHTML =
    '<i class="' + (data.codex ? "" : "off") + '"></i>Codex CLI';
  $("#ds").innerHTML =
    '<i class="' + (data.dsh ? "" : "off") + '"></i>DeepSeek Harness';
  if (first) {
    if (data.jobs.length) await select(data.jobs[0].id);
    else form();
    const version = data.version ? "v" + data.version : "旧版服务";
    $("#version").textContent = version;
    document.title = "DSGPT Studio · 工作台已连接 · " + version;
  }
  nav();
  if (!current || busy || first) return;
  let id = current,
    r = await api("get", { id });
  if (current !== id || busy) return;
  if (stamp !== JSON.stringify(r)) {
    let note = $("#note")?.value;
    if (r.state === "ready" && job.state !== "ready") tab = "diff";
    job = r;
    render();
    if (note && $("#note")) $("#note").value = note;
  }
}
async function select(id) {
  const serial = ++selection;
  const j = await api("get", { id });
  if (serial !== selection) return;
  job = j;
  current = id;
  tab = job.diff ? "diff" : job.state === "draft" ? "scope" : "logs";
  render();
  nav();
  window.scrollTo(0, 0);
}
function form(seed = {}) {
  selection++;
  job = null;
  current = null;
  nav();
  $("#crumb").textContent = "新建任务";
  $("#crumb").disabled = true;
  const options = (arr, value) =>
    arr
      .map(
        (x) =>
          "<option " +
          (x === value ? "selected" : "") +
          ">" +
          esc(x) +
          "</option>",
      )
      .join("");
  main.innerHTML =
    '<div class="hero"><div><h1>新建协作任务</h1><div class="meta">Codex 规划与复审　/　DeepSeek 实现　/　你决定是否写入</div></div>' +
    btn("sample", "填入示例") +
    '</div><div class="grid"><div class="stack">' +
    card(
      '<h2>任务内容</h2><label class="field">开发目标<textarea id="goal" rows="4" maxlength="4000" placeholder="描述希望实现的功能、限制和验收标准…">' +
        esc(seed.goal) +
        "</textarea></label>" +
        '<div class="field">项目目录<div class="row"><input id="root" placeholder="填写绝对路径或选择文件夹" value="' +
        esc(seed.root) +
        '">' +
        btn("folder", "浏览…") +
        "</div></div>" +
        '<div class="field">发送与修改范围　' +
        btn("files", "＋ 选择文件", "plain") +
        '<textarea id="paths" rows="5" placeholder="每行一个相对路径，例如 src/main.py。新文件可以直接填写路径。">' +
        esc((seed.paths || []).join("\n")) +
        '</textarea><div class="hint">最多 16 个 UTF-8 文本文件，合计不超过 6 万字符。不要选择密钥或隐私文件。</div></div>' +
        '<label><input id="unit" type="checkbox" ' +
        (seed.unit ? "checked" : "") +
        '> 运行 Python unittest，保护已选的 test_*.py</label><p class="hint">只运行可信用例。关闭时执行文件范围及支持的语法检查。</p>',
    ) +
    '<div class="actions">' +
    btn("draft", "保存并检查范围　→", "primary") +
    '</div></div><div class="stack">' +
    card(
      '<h2>执行设置</h2>' +
        (data.review_modes?.includes("on_demand")
          ? '<label class="field">Codex 复审策略<select id="reviewMode">' +
            '<option value="always">每轮复审（默认）</option>' +
            '<option value="on_demand" ' + (seed.review_mode === "on_demand" ? "selected" : "") +
            '>按需复审</option></select></label><p class="hint" id="modeHint"></p>'
          : '<p class="hint">当前服务仅支持每轮复审。关闭旧窗口并等待服务退出后重新启动，即可使用按需复审。</p>') +
        '<label class="field">DeepSeek 路线<select id="route">' +
        options(data.routes, seed.route) +
        '</select></label><label class="field">最多自动返工<select id="retries">' +
        options([0, 1, 2, 3], seed.retries ?? 3) +
        '</select></label><label class="field">参考费用阈值（元）<input id="budget" type="number" min="0.01" step="0.01" max="100" value="' +
        esc(seed.budget ?? 2) +
        '"></label><p class="hint">按 API 高峰价格估算，轮次之间检查。账号实际计费可能不同，单次请求可能超过阈值。</p>',
    ) +
    '<div class="notice"><b>半自动模式</b>确认范围后才会发送文件。所有修改先暂存，最后由你预览和确认写入。</div></div></div>';
  if ($("#reviewMode")) {
    const updateHint = () => {
      $("#modeHint").textContent = $("#reviewMode").value === "always"
        ? "每轮均由 Codex 复审，适合金额计算、权限和跨模块修改。"
        : $("#unit").checked
          ? "首轮只改一个已有 Python 文件，测试全部通过并调用其中的函数，且未求助时可跳过。写入前可补审。"
          : "未启用单元测试，仍会每轮复审。可勾选左侧测试并加入已有 test_*.py 文件。";
    };
    $("#reviewMode").onchange = $("#unit").onchange = updateHint;
    updateHint();
  }
  window.scrollTo(0, 0);
}
const skipped = (j) => j.review_state === "skipped";
const modeLabel = (j) => j.review_mode === "on_demand" ? "按需复审" : "每轮复审";
const reviewLabel = (j) => ({
  pending: "待复审", running: "正在复审", skipped: "已跳过", pass: "已通过",
  ask: "需确认", revise: "需返工", interrupted: "已中断",
})[j.review_state] || "无分项记录";
function stageTable(j) {
  const rows = j.stages || [];
  if (!rows.length) return '<p class="pad hint">暂无分阶段记录。旧任务只保留原有的用量合计。</p>';
  const names = {plan: "规划", implement: "实现", check: "检查", review: "复审"};
  return '<div class="pad stages"><h3>分阶段记录</h3><div class="trialTable"><table><thead><tr>' +
    ["轮次","环节","结果","秒","Codex","DeepSeek","DS 参考费用"].map(s=>"<th>"+s+"</th>").join("") +
    "</tr></thead><tbody>" + rows.map(r=>"<tr>" +
      [r.round || "—", names[r.phase], r.result, r.seconds.toFixed(2),
        r.codex.toLocaleString(), r.tokens.toLocaleString(), r.phase === "implement" ? "¥ " + r.cost.toFixed(4) : "—"].map(v=>"<td>"+esc(v)+"</td>").join("") +
      "</tr>" + (r.reason ? '<tr class="reviewReason"><td colspan="7">复审原因 · '+esc(r.reason)+'</td></tr>' : "")
    ).join("") + '</tbody></table></div>' +
    '<p class="hint">两列模型用量均为 token，含缓存输入。费用按 DeepSeek 高峰参考价估算，仅统计已收到的用量回执。耗时不含等待你操作的时间。</p></div>';
}
function flow(j) {
  let k = running.indexOf(j.state);
  if (j.state === "ready") k = 4;
  if (j.state === "done") k = 5;
  if (k < 0 && j.state !== "draft") k = j.checks ? 3 : j.plan ? 1 : 0;
  return card(
    [
      ["任务规划", "Codex", "tab-plan"],
      ["代码实现", "DeepSeek", "tab-diff"],
      ["独立检查", "本地运行", "tab-checks"],
      [skipped(j) ? "已跳过复审" : "代码复审", "Codex", "tab-review"],
      ["保存到项目", "人工确认", j.state === "ready" ? "apply" : "details"],
    ]
      .map(
        ([title, sub, action], i) =>
          (i ? '<div class="bar ' + (k >= i ? "ok" : "") + '"></div>' : "") +
          '<button data-act="' +
          action +
          '" class="step ' +
          (i === 3 && skipped(j) ? "bypass" : k > i ? "ok" : k === i ? "live" : "") +
          '"><b>' +
          (i === 3 && skipped(j) ? "–" : k > i ? "✓" : i + 1) +
          "</b><span><strong>" +
          title +
          "</strong><small>" +
          sub +
          "</small></span></button>",
      )
      .join(""),
    "flow",
  );
}
function logRows(j) {
  return j.logs
    .slice()
    .reverse()
    .map(
      ([t, m]) =>
        '<div class="log"><time>' +
        esc(t) +
        "</time><div><i></i>" +
        esc(m) +
        "</div></div>",
    )
    .join("");
}
function diffView(j) {
  const lines = j.diff
    .split("\n")
    .map(
      (l) =>
        '<span class="' +
        (l.startsWith("+")
          ? "plus"
          : l.startsWith("-")
            ? "minus"
            : l.startsWith("@")
              ? "hunk"
              : "") +
        '">' +
        esc(l || " ") +
        "</span>",
    )
    .join("");
  return j.diff ? '<pre class="code">' + lines + "</pre>" : "";
}
function changes(j) {
  if (j.changes) return j.changes;
  // A still-running 0.1.1 service does not yet include a file manifest.
  const lines = j.diff.split("\n");
  return j.paths.flatMap((path) => {
    const i = lines.findIndex(
      (line, i) => line === "--- a/" + path && lines[i + 1] === "+++ b/" + path,
    );
    if (i < 0) return [];
    return [
      { path, new: lines[i + 2]?.startsWith("@@ -0,0 ") ? undefined : false },
    ];
  });
}
function changeList(j) {
  return changes(j)
    .map(
      (c) =>
        '<div class="fileRow"><b>' +
        (c.new === true
          ? "新建"
          : c.new === false
            ? "修改"
            : "新建或填入空文件") +
        "</b><code>" +
        esc(c.path) +
        "</code></div>",
    )
    .join("");
}
function inspect(j, saving = false) {
  const d = $("#inspect"),
    body = $("#inspectBody");
  const section = (title, text) =>
    text
      ? "<section><h3>" +
        title +
        '</h3><div class="prose">' +
        text +
        "</div></section>"
      : "";
  const target = section("项目目录", esc(j.root));
  $("#inspectTitle").textContent = saving
    ? "预览写入 · " + changes(j).length + " 个文件"
    : "任务详情";
  $("#back").textContent = saving ? "取消，保留暂存结果" : "关闭详情";
  $("#commit").hidden = !saving;
  if (saving) {
    const existing = changes(j).some((c) => c.new !== true);
    body.innerHTML =
      '<div class="notice"><b>现在还没有改动项目</b>点击下方“确认保存到项目”后，将一次应用以下全部修改。关闭或取消会保留暂存结果。</div>' +
      (skipped(j) ? '<div class="notice warn"><b>此版本未经过 Codex 复审</b>请仔细检查差异。可取消预览，返回任务补审。</div>' : "") +
      target +
      section("将保存的文件", changeList(j)) +
      '<div class="note">' +
      (existing
        ? "已有文件将先备份到 " +
          esc(j.backup || ".local/backups/" + j.id) +
          "，再替换原文。新文件会直接创建。"
        : "只创建新文件，没有旧版本需要备份。") +
      "如项目文件已变化，会阻止覆盖。不会提交到 Git 或发布。</div>" +
      "<h3>文件差异</h3>" +
      diffView(j);
  } else {
    body.innerHTML =
      '<div class="row">' +
      tag(j) +
      '<span class="muted">' +
      esc(j.origin) +
      " · " +
      esc(j.created) +
      " · " +
      esc(j.id) +
      "</span></div>" +
      section("完整任务目标", esc(j.goal)) +
      target +
      section("任务中的文件", j.paths.map(esc).join("\n")) +
      (!j.trial ? section(
        j.state === "done" ? "已保存的文件" : "暂存的文件",
        changeList(j),
      ) : "") +
      section(
        "执行设置",
        esc(j.route) +
          " · 已执行 " +
          j.round +
          " 轮 · " +
          (j.unit ? "已启用 Python 单元测试" : "未启用单元测试"),
      ) +
      section("补充要求", (j.notes || []).map(esc).join("\n")) +
      (!j.trial && j.review_state ? section("复审策略", esc(modeLabel(j) + " · " + reviewLabel(j) +
        (j.review_reason ? "\n" + j.review_reason : ""))) : "") +
      section(
        "Codex 规划与验收标准",
        j.plan &&
          esc(j.plan.plan) +
            "\n" +
            j.plan.criteria.map((c) => "• " + esc(c)).join("\n"),
      ) +
      section("独立检查", esc(j.checks).replace(/\r/g, "")) +
      section(j.trial ? "实验结论" : "处理反馈", esc(j.feedback)) +
      (j.stages?.length ? stageTable(j) : "") +
      "<h3>运行记录</h3>" +
      logRows(j);
  }
  d.returnValue = "";
  return new Promise((resolve) => {
    d.onclose = () => resolve(saving && d.returnValue === "save");
    $("#back").onclick = $("#dismiss").onclick = () => d.close("back");
    $("#commit").onclick = () => d.close("save");
    d.showModal();
    body.scrollTop = 0;
  });
}
function panel(j) {
  let content = {
    diff: diffView(j),
    scope:
      '<div class="pad"><h3>任务目标</h3><div class="prose">' +
      esc(j.goal) +
      '</div><hr><h3>项目文件</h3><div class="list">' +
      j.paths.map(esc).join("<br>") +
      "</div><p>" +
      esc(j.root) +
      "</p><hr><p>Python 单元测试 · " +
      (j.unit ? "已开启，测试文件受保护" : "未开启") +
      "</p></div>",
    plan: j.plan
      ? '<div class="pad prose">' +
        esc(j.plan.plan) +
        "<hr><h3>验收标准</h3>" +
        j.plan.criteria.map((x) => "• " + esc(x)).join("\n") +
        "</div>"
      : "",
    checks: j.checks
      ? '<pre class="pad">' + esc(j.checks.replace(/\r/g, "")) + "</pre>"
      : "",
    review: j.feedback || j.review_reason
      ? '<div class="pad prose">' + (j.review_reason ? "<b>"+esc(reviewLabel(j))+"</b> · "+esc(j.review_reason)+"\n" : "") + esc(j.feedback) + "</div>"
      : "",
    usage: stageTable(j),
    logs: '<div class="pad">' + logRows(j) + "</div>",
  };
  return card(
    '<div class="tabs">' +
      Object.entries({
        diff: "文件差异",
        checks: "独立检查",
        plan: "规划",
        review: "复审",
        usage: "用量明细",
        logs: "运行日志",
        scope: "任务范围",
      })
        .map(([k, v]) => btn("tab-" + k, v, k === tab ? "chosen" : ""))
        .join("") +
      "</div>" +
      (content[tab] || '<div class="empty">本阶段暂无结果</div>'),
    "",
  );
}
function renderTrial(j) {
  const rows = [...j.trial.rows].sort((a,b) => a.arm.localeCompare(b.arm));
  const total = j.trial.hiddenTotal ?? 24;
  const metrics = [
    ["公开测试", r => r.public + "/8"],
    ["首轮隐藏", r => r.first + "/" + total],
    ["最终隐藏", r => r.hidden + "/" + total],
    ["总用时", r => r.seconds.toFixed(2) + " 秒"],
    ["调用 / 返工", r => r.calls + " 次 / " + (r.rounds - 1) + " 次"],
    ["Codex tokens", r => r.codex.toLocaleString()],
    ["DeepSeek tokens", r => r.deepseek.toLocaleString()],
    ["DS 参考费用", r => "¥ " + r.reference.toFixed(4)],
  ];
  if (rows.every(r => r.review != null)) {
    metrics.splice(3, 0, ["审查记录", r => r.review]);
    metrics.push(["Codex 缓存输入", r => r.cxCache.toLocaleString()],
      ["DeepSeek 缓存输入", r => r.dsCache.toLocaleString()]);
  }
  const table = (list) => '<div class="trialTable"><table><thead><tr><th>指标</th>' +
    rows.map(r=>"<th>"+esc(r.arm)+" · "+esc(r.name)+"</th>").join("") +
    "</tr></thead><tbody>" + list.map(([name,value])=>"<tr><td>"+esc(name)+"</td>"+
    rows.map(r=>"<td>"+esc(value(r))+"</td>").join("")+"</tr>").join("")+"</tbody></table></div>";
  const categories = Object.keys(rows[0].scores).map(name=>[name,r=>r.scores[name]+"/4"]);
  main.innerHTML = '<div class="stack"><div><div class="row">'+tag(j)+
    '<span class="muted">'+esc(j.created)+'　·　实际顺序 '+esc(j.trial.order.join(" → "))+
    '</span></div><h1>'+esc(j.goal.split("\n")[0])+'</h1></div>'+
    '<div class="notice"><b>本轮结论</b>'+esc(j.feedback)+'</div>'+
    card('<h2>交付结果与用量</h2>'+table(metrics)+
    '<p class="hint">耗时包括规划、实现、公开测试和实际发生的复审。两家 token 口径不同，均含缓存输入。DS 参考费用按 Flash API 高峰价估计，与账号实际扣费可能不同。</p>')+
    card('<h2>隐藏测试分项</h2>'+table(categories)+
    '<p>每类 4 组，全部交卷后统一评分。每组测试内的全部用例均须通过。</p>')+
    card('<h2>各组最终代码</h2>'+rows.map(r=>'<details class="trialCode"><summary>'+
    esc(r.arm+" · "+r.name)+"</summary><pre>"+esc(r.code)+"</pre></details>").join("")+
    '<hr><p>实验文件保存在 '+esc(j.root)+'</p>')+
    card('<h2>各次调用耗时</h2>'+logRows(j))+'</div>';
}
function render() {
  let j = job;
  stamp = JSON.stringify(j);
  $("#crumb").textContent = "任务详情";
  $("#crumb").disabled = false;
  if (j.trial) return renderTrial(j);
  let run = running.includes(j.state),
    finished = ["cancelled", "done"].includes(j.state);
  let actions = run
    ? btn("pause", "暂停任务")
    : btn("copy", "复制为新任务") +
      (finished
        ? ""
        : j.state === "draft"
          ? btn("start", "确认执行", "primary")
          : j.state === "ready"
            ? btn("apply", "预览写入　→", "primary")
            : btn("start", "继续运行", "primary"));
  let title = j.goal.split("\n")[0];
  if (title.length > 54) title = title.slice(0, 54) + "…";
  main.innerHTML =
    '<div class="hero"><div><div class="row">' +
    tag(j) +
    '<span class="muted">' +
    esc(j.origin) +
    "　·　" +
    j.created +
    "</span></div><h1>" +
    esc(title) +
    '</h1><div class="meta">' +
    esc(j.root) +
    "　 ·　 " +
    j.paths.length +
    ' 个文件</div></div><div class="actions">' +
    actions +
    "</div></div>" +
    flow(j) +
    (skipped(j) ? '<div class="notice warn reviewBanner"><div><b>此版本未经过 Codex 复审</b>' +
      esc(j.review_reason) + '。通过测试仍可能遗漏边界情况。</div>' +
      (j.state === "ready" ? btn("review", "补做 Codex 复审") : "") + '</div>' : "") +
    (j.state === "ready"
      ? '<div class="writeHint"><b>修改已暂存，项目尚未改动。</b>点击“预览写入”查看 ' +
        changes(j).length +
        " 个文件的差异，最后确认才会保存。</div>"
      : "") +
    '<div class="grid"><div class="stack">' +
    (j.state === "failed" || j.state === "paused"
      ? '<div class="notice"><b>' +
        states[j.state] +
        "</b>" +
        esc(j.logs.at(-1)[1]) +
        "</div>"
      : "") +
    (j.inbox.length
      ? '<div class="notice"><b>Codex 消息</b>' +
        j.inbox.map(esc).join("\n") +
        "</div>"
      : "") +
    panel(j) +
    (j.feedback && tab !== "review"
      ? '<div class="notice"><b>处理反馈</b>' + esc(j.feedback) + "</div>"
      : "") +
    (!run && !finished
      ? card(
          '<h3>补充指导</h3><textarea id="note" rows="2" maxlength="2000" placeholder="选填，补充本轮的要求或限制…"></textarea><div class="between"><span class="hint">' +
            (j.inbox.length
              ? btn("use", "填入最新建议", "plain")
              : "执行时会消耗模型额度") +
            "</span>" +
            (j.state === "draft" ? "" : btn("start", "追加一轮　↗", "plain")) +
            "</div>",
        )
      : "") +
    '</div><div class="stack">' +
    card(
      '<div class="between"><h3>执行概况</h3><span class="tag">' +
        esc(j.route) +
        "</span></div>" +
        kv("执行轮次", j.round + " 轮") +
        kv("复审策略", modeLabel(j)) +
        (j.review_state ? kv("本轮复审", reviewLabel(j)) : "") +
        kv("自动返工上限", j.retries + " 次") +
        kv("单元测试", j.unit ? "已开启" : "未开启") +
        '<hr><div class="between"><h3>用量记录</h3>' + btn("tab-usage","明细","plain") + '</div>' +
        (j.stages?.length ? kv("模型调用 / 阶段耗时",
          j.stages.filter(r=>r.phase !== "check").length+" 次 / "+
          j.stages.reduce((s,r)=>s+r.seconds,0).toFixed(2)+" 秒") : "") +
        kv("DeepSeek", j.tokens.toLocaleString() + " tokens") +
        kv("Codex", j.codex.toLocaleString() + " tokens") +
        '<div class="metric">¥ ' +
        j.cost.toFixed(4) +
        " <span>/ " +
        j.budget +
        ' 元</span></div><p class="hint">DeepSeek 高峰价参考估算，仅供对比。账号账单以服务商为准。</p>',
    ) +
    card(
      '<div class="between"><h3>最近动态</h3>' +
        btn("tab-logs", "全部", "plain") +
        "</div>" +
        j.logs
          .slice(-3)
          .reverse()
          .map(
            ([t, m]) =>
              '<div class="log"><div><time>' +
              t +
              "</time><p>" +
              esc(m.slice(0, 75)) +
              "</p></div></div>",
          )
          .join(""),
    ) +
    (!run && !finished ? btn("cancel", "取消任务", "danger") : "") +
    "</div></div>";
}
async function act(a) {
  if (a === "details") return inspect(job);
  if (a.startsWith("tab-")) {
    let note = $("#note")?.value;
    tab = a.slice(4);
    render();
    if (note) $("#note").value = note;
    return;
  }
  if (a === "sample")
    return form({
      root: data.example,
      goal: "为 clamp 增加可配置的上下界\n给 score.py 的 clamp 函数增加可选参数 lower 和 upper，默认值分别为 0 和 100。下界大于上界时抛出 ValueError，保留原有调用方式并更新中文文档字符串。不要修改测试。",
      paths: ["score.py", "test_score.py"],
      unit: true,
    });
  if (a === "copy") return form(job);
  if (a === "use") {
    $("#note").value = job.inbox[0];
    return;
  }
  if (a === "folder") {
    let v = await api(a);
    if (v) $("#root").value = v;
    return;
  }
  if (a === "files") {
    let v = await api(a);
    if (!v.length) return;
    let root =
      $("#root").value.trim().replaceAll("\\", "/").replace(/\/$/, "") ||
      v[0].split("/").slice(0, -1).join("/");
    if (v.some((f) => !f.toLowerCase().startsWith(root.toLowerCase() + "/")))
      throw Error("所选文件不在项目目录下");
    $("#root").value = root;
    $("#paths").value = [
      ...new Set([
        ...$("#paths").value.split("\n").filter(Boolean),
        ...v.map((f) => f.slice(root.length + 1)),
      ]),
    ].join("\n");
    return;
  }
  if (a === "draft") {
    const field = (id) => $("#" + id).value;
    if (!field("paths").trim() || !field("root").trim())
      throw Error("请填写目录和文件范围");
    let j = await api(a, {
      goal: field("goal"),
      root: field("root"),
      paths: field("paths").split("\n"),
      unit: $("#unit").checked,
      review_mode: $("#reviewMode")?.value || "always",
      route: field("route"),
      budget: +field("budget"),
      retries: +field("retries"),
    });
    return select(j.id);
  }
  const j = job,
    note = $("#note")?.value || "";
  if (a === "review") {
    if (!skipped(j) || j.state !== "ready") throw Error("此版本无法补审");
    if (note.trim()) throw Error("补审只检查当前版本。请先保留并清空补充指导，或选择追加一轮。");
    if (!await confirmBox("补做 Codex 复审？",
      "将原始文件、当前暂存版本和测试结果发给 Codex，仅调用一次复审，消耗 Codex 额度。不会重新生成代码或写入项目。若要求修改，任务会暂停。",
      "确认补审")) return;
  }
  if (a === "apply") {
    if (j.state !== "ready" || !changes(j).length)
      throw Error("没有可保存的文件");
    if (!(await inspect(j, true))) return;
    const latest = await api("get", { id: j.id });
    if (
      latest.state !== "ready" ||
      latest.diff !== j.diff ||
      latest.root !== j.root
    )
      throw Error("任务结果已经变化，请重新预览。");
  }
  if (
    a === "cancel" &&
    !(await confirmBox("取消任务？", "保留本地记录，不写入项目。", "取消任务"))
  )
    return;
  if (
    a === "start" &&
    !(await confirmBox(
      "确认发送并执行？",
      j.root +
        "\n" +
        j.paths.join("\n") +
        "\n\n任务和列出的文件内容将发送到 Codex 和 DeepSeek（" +
        j.route +
        "），会消耗额度。请先排除机密。" +
        (j.unit ? "将在受限沙箱执行所选的可信 Python 用例。" : "") +
        "\n\n" + modeLabel(j) +
        (j.review_mode === "on_demand" ? " · 符合测试条件时可能跳过 Codex 复审，写入前可补审。" : "。") +
        "费用在轮次间检查，单轮可能超额。原项目需另行确认写入。",
      "开始运行",
    ))
  )
    return;
  await api(a, { id: j.id, note });
  await select(j.id);
}
document.onclick = async (ev) => {
  const b = ev.target.closest("button");
  if (!b || busy || (!b.dataset.job && !b.dataset.act)) return;
  busy = true;
  b.disabled = true;
  try {
    if (b.dataset.job === current && job) await inspect(job);
    else if (b.dataset.job) await select(b.dataset.job);
    else await act(b.dataset.act);
  } catch (e) {
    toast(e.message);
  } finally {
    b.disabled = false;
    busy = false;
  }
};
$("#create").onclick = () => {
  if (data && !busy) form();
};
$("#search").oninput = () => {
  if (data) nav();
};
$("#help").onclick = () =>
  confirmBox(
    "使用指南",
    "1　新建任务，或打开 Codex 通过 dsgpt_dispatch 派发的草稿。\n\n2　确认目标、文件、模型路线和复审策略。默认每轮复审。按需模式仅在满足测试条件时跳过，写入前可补审。\n\n3　查看规划、测试、用量明细和复审记录。需要时可暂停，补充要求后继续。\n\n4　检查差异，确认后写入。关闭窗口不会中止任务，请先暂停。\n\n顶部圆点仅表示本地程序已找到。账号与配额状态以实际调用为准。",
    "知道了",
  );
refresh(true).catch((e) => toast(e.message));
setInterval(() => {
  if (!busy && !disconnected) refresh(!data).catch((e) => toast(e.message));
}, 2300);
