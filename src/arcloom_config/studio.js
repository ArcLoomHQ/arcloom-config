"use strict";
const $ = id => document.getElementById(id);
const roleNames = {user: "使用者", builder: "搭建者", publisher: "发布审批"};
const hints = {
  user: "向当前版本提交请求，查看结果和实际调用次数。",
  builder: "从已登记的方案中选择配置，试跑草稿，再交给独立评测。",
  publisher: "核对候选得分和配置，再决定发布或恢复已验证的版本。"
};
const errors = {
  forbidden: "启动凭据已失效。请从本机终端重新打开完整链接。",
  denied: "当前操作未获授权，或候选未满足发布条件。",
  stale: "当前版本已变化。请刷新版本后重新提交。",
  invalid: "配置、输入或版本锁不匹配。请检查字段和已安装的组件。",
  component_error: "组件执行失败，当前请求未完成。请检查宿主配置。"
};
let state, active, draft, previewID = 0, busy = false, highlight;
const key = location.hash.slice(1) || sessionStorage.getItem("session") || "";
if (key) sessionStorage.setItem("session", key);
history.replaceState(null, "", "/");

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function notify(text, failed=false) {
  $("notice").hidden = !text;
  $("notice").textContent = text;
  $("notice").className = failed ? "error" : "";
}
async function api(action, args={}) {
  const res = await fetch("/api", {method:"POST", headers:{"Content-Type":"application/json",
      "X-ArcLoom-Key": key}, body:JSON.stringify({action, ...args})});
  const body = await res.json();
  if (!res.ok) throw Error(errors[body.error] || "请求失败");
  return body;
}
async function perform(work) {
  if (busy) return;
  busy = true;
  notify("");
  const targets = Array.from(document.querySelectorAll("button,select,textarea"));
  targets.forEach(n => n.disabled = true);
  try { await work(); }
  catch (err) { notify(err.message, true); }
  finally { busy = false; targets.forEach(n => n.disabled = false); }
}
const clone = obj => JSON.parse(JSON.stringify(obj));
const find = doc => state.catalog.find(p => p.harness === doc.harness && p.version === doc.version);
function label(doc) {
  const p = find(doc);
  return p ? p.label + " · v" + p.version : doc.harness + " · v" + doc.version;
}
function selected(doc) {
  const p = find(doc);
  if (!p) return Object.values(doc.choices).join(" / ");
  return p.settings.map(f => (f.choices.find(c => c.key === doc.choices[f.key]) || {}).label).join(" / ");
}
function describe(doc) {
  const n = el("div");
  n.append(el("strong", label(doc)), el("small", selected(doc) || "固定配置"));
  return n;
}
async function preview() {
  const id = ++previewID;
  $("code").value = JSON.stringify(draft, null, 2);
  $("preview").textContent = "正在核对装配信息…";
  try {
    const res = await api("preview", {definition:draft});
    if (id === previewID) $("preview").textContent =
      "定义 " + res.definition.slice(0, 10) + "  ·  " + res.components + " 个选择项  ·  " + res.packages + " 个依赖包";
  } catch (err) {
    if (id === previewID) $("preview").textContent = err.message;
  }
}
function edit(doc) {
  draft = clone(doc);
  const current = find(draft);
  $("presets").replaceChildren();
  for (const p of state.catalog) {
    const n = el("button", undefined, "option");
    n.setAttribute("aria-pressed", String(current === p));
    const inner = el("div");
    inner.append(el("b", p.label + " · v" + p.version), el("small", p.description));
    n.append(inner);
    n.onclick = () => {
      if (p === current) return;
      edit({apiVersion:draft.apiVersion, harness:p.harness, version:p.version,
            choices:Object.fromEntries(p.settings.map(f => [f.key, f.choices[0].key]))});
    };
    $("presets").append(n);
  }
  $("settings").replaceChildren();
  for (const f of current?.settings || []) {
    const select = el("select");
    select.id = "choice-" + f.key;
    const lbl = el("label", f.label);
    lbl.htmlFor = select.id;
    for (const c of f.choices) select.add(new Option(c.label, c.key));
    select.value = draft.choices[f.key];
    select.onchange = () => { draft.choices[f.key] = select.value; preview(); };
    $("settings").append(lbl, select);
  }
  preview();
}
function confirmChange(title, message, action) {
  $("confirmTitle").textContent = title;
  $("confirmBody").textContent = message;
  $("accept").onclick = () => { $("confirm").close(); perform(action); };
  $("cancel").onclick = () => $("confirm").close();
  $("confirm").showModal();
}
function renderReviews() {
  const publisher = state.role === "publisher";
  $("scores").replaceChildren();
  if (!state.reviews.length) $("scores").append(el("div","尚无候选。搭建者提交评测后，结果会显示在这里。","empty"));
  for (const row of state.reviews) {
    const line = el("article", undefined, "item");
    const score = row.score;
    const source = row.actor === "optimizer" ? "自动搜索" : "手动提交";
    const counts = score.before + " / " + score.total + " → " + score.after + " / " + score.total;
    const verdict = el("div", counts, "score");
    verdict.append(el("small", source + " · 退化 " + score.regressions + " 题"));
    const status = row.eligible ? (row.id === highlight ? "推荐 · 待审批" : "待审批") : "未通过";
    const info = describe(row.definition);
    info.append(el("small", "评测 " + row.id.slice(0,10) + " · 锁 " + row.fingerprint.slice(0,10)));
    line.append(info, verdict, el("span", status, row.eligible ? "tag good" : "tag warn"));
    if (publisher && row.eligible) {
      const button = el("button", "审批发布", "primary");
      button.onclick = () => confirmChange("发布候选版本？",
        label(row.definition) + " · " + selected(row.definition) + "\n验证通过 " + counts +
        "\n新任务使用新版本，已开始的任务继续使用旧计划。", async () => {
          const done = await api("publish", {review:row.id, approval:row.id});
          await refresh();
          notify("已发布第 " + done.generation + " 代。");
        });
      line.append(button);
    } else if (!publisher) {
      const button = el("button", "载入草稿", "secondary");
      button.onclick = () => { edit(row.definition); $("builder").scrollIntoView({behavior:"smooth"}); };
      line.append(button);
    }
    $("scores").append(line);
  }
}
function renderHistory() {
  $("versions").replaceChildren();
  for (const record of state.history) {
    const n = el("article", undefined, "item");
    const id = el("div", "第 " + record.generation + " 代");
    id.append(el("small", "锁 " + record.fingerprint.slice(0,12)));
    const time = el("div", {initial:"初次装配", publish:"审批发布", restore:"恢复旧锁"}[record.action]);
    time.append(el("small", new Date(record.created).toLocaleString("zh-CN", {hour12:false})));
    n.append(id, describe(record.definition), time);
    if (record.id === active.id) n.append(el("span","使用中","tag good"));
    else if (state.role === "publisher") {
      const revert = el("button","按锁回退","secondary");
      revert.onclick = () => confirmChange("恢复第 " + record.generation + " 代的配置？",
        label(record.definition) + " · " + selected(record.definition) + "\n核对原锁后创建新代次，保留全部发布记录。",
        async () => {
          const res = await api("restore", {target:record.id, parent:active.id, approval:record.restore});
          await refresh();
          notify("已按原锁恢复，当前为第 " + res.generation + " 代。");
        });
      n.append(revert);
    }
    $("versions").append(n);
  }
}
async function refresh(reset=false) {
  state = await api("state");
  const editor = state.role === "builder", user = state.role === "user";
  const previous = active;
  active = user ? state : state.history[0];
  $("title").textContent = state.title;
  document.title = state.title + " · ArcLoom Studio";
  $("role").textContent = roleNames[state.role];
  $("help").textContent = hints[state.role];
  $("active").textContent = "第 " + active.generation + " 代运行中" + (user ? "" : "  ·  " + label(active.definition));
  $("builder").hidden = $("trial").hidden = !editor;
  $("panels").classList.toggle("single", !editor);
  $("panels").hidden = false;
  if (!previous) $("request").value = state.example;
  if (editor && (reset || !draft || previous?.id !== active.id)) edit(active.definition);
  $("reviews").hidden = $("history").hidden = user;
  if (!user) { renderReviews(); renderHistory(); }
}
function execute(trial) {
  perform(async () => {
    const args = {request:$("request").value};
    if (trial) args.definition = draft;
    const result = await api(trial ? "trial" : "run", args);
    $("output").hidden = false;
    $("empty").hidden = true;
    $("target").textContent = trial ? "草稿 · " + label(draft) : "发布版 · 第 " + result.generation + " 代";
    $("status").textContent = result.status;
    $("answer").textContent = result.answer || "没有可交付的答复";
    $("runid").textContent = result.run;
    $("stats").replaceChildren();
    for (const [name, count] of [["策略调度", result.dispatches], ["模型请求", result.steps], ["工具调用", result.tools]]) {
      const tile = el("div", undefined, "stat");
      tile.append(el("b", count), el("small", name));
      $("stats").append(tile);
    }
    $("timeline").replaceChildren(...result.events.map(evt => el("li",evt)));
  });
}
$("run").onsubmit = evt => { evt.preventDefault(); execute(false); };
$("trial").onclick = () => execute(true);
$("refresh").onclick = () => perform(() => refresh());
$("reset").onclick = () => edit(active.definition);
$("import").onclick = () => perform(async () => {
  const raw = $("code").value;
  const doc = await api("import", {text:raw});
  edit(doc);
  notify("已载入草稿。尚未发布。");
});
$("save").onclick = () => {
  const file = new Blob([JSON.stringify(draft,null,2)], {type:"application/json"});
  const link = el("a");
  link.href = URL.createObjectURL(file);
  link.download = "harness.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href),1000);
};
$("propose").onclick = () => perform(async () => {
  if (!confirmDraft()) return;
  const response = await api("propose", {parent:active.id, definition:draft});
  highlight = null;
  await refresh();
  notify(response.eligible ? "评测通过，等待独立审批。" : "未满足通过数提升且无退化的条件，当前版本不变。");
});
function confirmDraft() {
  if (draft.harness === active.definition.harness && draft.version === active.definition.version &&
      Object.keys(draft.choices).every(k => draft.choices[k] === active.definition.choices[k])) {
    notify("请先选择与当前版本不同的配置。", true);
    return false;
  }
  return true;
}
$("search").onclick = () => perform(async () => {
  const outcome = await api("optimize", {parent:active.id});
  highlight = outcome.best;
  await refresh();
  notify("已比较 " + outcome.tested + " 个候选。" + (highlight ? "推荐项已标记，仍需审批。" : "没有符合条件的改动。"));
});
perform(() => refresh(true));
