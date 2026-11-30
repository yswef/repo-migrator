/* Repo Migrator UI. Talks to Python through window.pywebview.api; long jobs are polled. */
let LANG = (function () { try { return localStorage.getItem("lang") || "ar"; } catch (e) { return "ar"; } })();
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const api = () => window.pywebview.api;
const state = { init: null, scan: null, selected: new Set(), primary: "", srcType: "local", hist: "linear",
                gh: null, running: false, lastResult: null };

function T() { return I18N[LANG]; }
function t(key, p) {
  let s = T()[key];
  if (s === undefined) s = I18N.en[key];
  if (s === undefined) return key;
  if (typeof s === "string" && p) for (const k in p) s = s.replace("{" + k + "}", p[k]);
  return s;
}
function esc(v) { return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function toast(msg, ms) { const el = $("#toast"); el.textContent = msg; el.style.display = "block"; clearTimeout(toast.h); toast.h = setTimeout(() => (el.style.display = "none"), ms || 5000); }

/* ------------------------------------------------------------------ language */
function addTips(root) {
  const tips = T().tips || {};
  (root || document).querySelectorAll("[data-i18n]").forEach((el) => {
    if (el.tagName === "BUTTON" || el.tagName === "OPTION") return;
    const key = el.dataset.i18n; const old = el.querySelector(":scope > .q"); if (old) old.remove();
    if (!tips[key]) return;
    const q = document.createElement("span"); q.className = "q"; q.textContent = "?"; q.tabIndex = 0; q.dataset.tip = tips[key];
    q.onclick = (e) => { e.preventDefault(); e.stopPropagation(); showTip(q); };
    el.appendChild(q);
  });
}
function showTip(q) {
  const tip = $("#tip"); tip.textContent = q.dataset.tip; tip.style.display = "block";
  const r = q.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
  let left = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), window.innerWidth - w - 8);
  let top = r.bottom + 8; if (top + h > window.innerHeight - 8) top = Math.max(8, r.top - h - 8);
  tip.style.left = left + "px"; tip.style.top = top + "px";
}
document.addEventListener("mouseover", (e) => { const q = e.target.closest && e.target.closest(".q"); if (q) showTip(q); });
document.addEventListener("mouseout", (e) => { if (e.target.closest && e.target.closest(".q")) $("#tip").style.display = "none"; });
document.addEventListener("focusin", (e) => { if (e.target.classList && e.target.classList.contains("q")) showTip(e.target); });
document.addEventListener("focusout", () => ($("#tip").style.display = "none"));
document.addEventListener("scroll", () => ($("#tip").style.display = "none"), true);

function applyLang() {
  document.documentElement.lang = LANG;
  document.documentElement.dir = LANG === "ar" ? "rtl" : "ltr";
  $$("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
  $("#langBtn").textContent = LANG === "ar" ? "EN" : "عربي";
  $("#srcLabel").textContent = t(state.srcType === "local" ? "src_path" : "src_url");
  $("#lkManual").innerHTML = T().lk_manual_list.map((x) => "<li>" + esc(x) + "</li>").join("");
  buildHistOptions(); buildSteps(); updateRecreateLabels();
  if (state.scan) renderScan();
  if (state.gh) renderGh(state.gh, $("#ghOut"));
  if (state.lastResult) renderResult(state.lastResult);
  refreshOptions(); addTips();
}
$("#langBtn").onclick = () => { LANG = LANG === "ar" ? "en" : "ar"; try { localStorage.setItem("lang", LANG); } catch (e) {} applyLang(); };

/* ------------------------------------------------------------------ tabs */
function showTab(name) {
  $$("nav button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  $$(".tab").forEach((s) => s.classList.toggle("on", s.id === "tab-" + name));
  if (name === "options") refreshOptions();
  if (name === "github" && !$("#ghUrl").value) $("#ghUrl").value = guessGithubUrl();
  if (name === "lock" && !$("#lkUrl").value) $("#lkUrl").value = $("#targetUrl").value || guessGithubUrl();
}
$$("nav button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));
function guessGithubUrl() { const v = $("#srcPath").value.trim(); return /github\.com/.test(v) ? v : ""; }

/* ------------------------------------------------------------------ source */
$$("#srcSeg button").forEach((b) => (b.onclick = () => {
  state.srcType = b.dataset.v;
  $$("#srcSeg button").forEach((x) => x.classList.toggle("on", x === b));
  $("#browseSrc").classList.toggle("hide", state.srcType !== "local");
  $("#srcLabel").textContent = t(state.srcType === "local" ? "src_path" : "src_url");
  $("#uncBox").classList.toggle("hide", state.srcType !== "local");
  $("#wipeRow").classList.toggle("hide", state.srcType !== "local");
}));
$("#browseSrc").onclick = async () => {
  const p = await api().browse(); if (!p) return;
  $("#srcPath").value = p;
  const id = await api().identity_for(p);
  if (id.name && !$("#name").value) $("#name").value = id.name;
  if (id.email && !$("#email").value) $("#email").value = id.email;
};
$("#browseOut").onclick = async () => { const p = await api().browse(); if (p) $("#outDir").value = p; };
function tokenWarn(u) {
  if (u.kind !== "classic") return "";
  const miss = ["repo", "workflow"].filter((x) => u.scopes.indexOf(x) < 0);
  return miss.length ? "\n⚠ " + (LANG === "ar" ? "ينقص الصلاحيات: " : "Missing scopes: ") + miss.join(", ") : "";
}
$("#whoBtn").onclick = async () => {
  const token = $("#token").value.trim(); if (!token) { toast(t("token")); return; }
  const r = await api().github_user(token);
  if (r.ok) { toast(t("token_ok", { login: r.user.login }) + " (" + r.user.kind + ")" + tokenWarn(r.user), 7000); state.user = r.user; }
  else toast(r.error + (r.code && T().hints[r.code] ? "\n\n" + T().hints[r.code] : ""), 9000);
};
$("#helpBtn").onclick = () => {
  const box = $("#helpBox");
  if (!box.classList.contains("hide")) { box.classList.add("hide"); return; }
  box.innerHTML = "<b>" + esc(t("help_title")) + "</b><ol>" + T().help_steps.map((x) => "<li>" + x + "</li>").join("") + "</ol>" +
    '<button class="b" id="openTok">' + esc(t("help_open")) + '</button><p class="small">' + T().help_why + '</p><p class="small mute">' + T().help_need + "</p>";
  box.classList.remove("hide");
  $("#openTok").onclick = () => api().open_url("https://github.com/settings/tokens/new?scopes=repo,workflow&description=Repo%20Migrator");
};
$("#diagBtn").onclick = async () => {
  $("#diagBtn").disabled = true; $("#diagOut").innerHTML = '<div class="mute small" style="margin-top:8px">…</div>';
  const p = await runJob("diagnose", { token: $("#token").value.trim(), proxy: $("#proxy").value.trim() });
  $("#diagBtn").disabled = false; if (!p || p.state !== "done") { $("#diagOut").innerHTML = ""; return; }
  const c = {}; p.result.checks.forEach((x) => (c[x.key] = x));
  let html = '<div class="dg">' + p.result.checks.map((x) => '<span class="' + (x.ok ? "ok" : "no") + '">' + (x.ok ? "✔" : "✘") + "</span><span>" + esc(t("dg_" + x.key)) +
    (x.detail ? ' <span class="mute small ltr">' + esc(x.detail) + "</span>" : "") + "</span>").join("") + "</div>";
  let adv = "";
  if (c.dns && !c.dns.ok) adv = t("dg_adv_dns");
  else if (c.py && !c.py.ok && c.curl && c.curl.ok) adv = t("dg_adv_py");
  else if (c.py && !c.py.ok && c.curl && !c.curl.ok && c.git && c.git.ok) adv = t("dg_adv_py");
  else if (c.git && !c.git.ok) adv = t("dg_adv_all");
  html += adv ? '<div class="notice">' + esc(adv) + "</div>" : '<div class="okbox">' + esc(t("dg_ok")) + "</div>";
  $("#diagOut").innerHTML = html;
};
$("#noreplyBtn").onclick = async () => {
  const token = $("#token").value.trim();
  if (!token) { toast(t("token")); return; }
  const r = await api().github_user(token);
  if (!r.ok) { toast(r.error); return; }
  $("#email").value = r.user.noreply; if (!$("#name").value) $("#name").value = r.user.name;
};

/* ------------------------------------------------------------------ jobs */
async function runJob(kind, params, onEvent) {
  const r = await api().start(kind, params);
  if (!r.ok) { toast(t("busy")); return null; }
  let since = 0;
  return new Promise((resolve) => {
    const tick = async () => {
      let p;
      try { p = await api().poll(since); } catch (e) { setTimeout(tick, 600); return; }
      since = p.next;
      if (onEvent) p.events.forEach(onEvent);
      if (p.state === "running") setTimeout(tick, 300); else resolve(p);
    };
    tick();
  });
}

/* ------------------------------------------------------------------ analyze */
$("#analyzeBtn").onclick = async () => {
  const source = $("#srcPath").value.trim();
  if (!source) { toast(t("src_title")); return; }
  $("#anaErr").classList.add("hide"); $("#anaBar").classList.remove("hide"); $("#analyzeBtn").disabled = true;
  $("#analyzeBtn").textContent = t("analyzing");
  const p = await runJob("analyze", { source_type: state.srcType, source, token: $("#token").value.trim(), proxy: $("#proxy").value.trim(),
    name: $("#name").value.trim(), email: $("#email").value.trim(), patterns: currentPatterns() }, (ev) => {
    if (ev.t === "log") appendLog(ev);
  });
  $("#anaBar").classList.add("hide"); $("#analyzeBtn").disabled = false; $("#analyzeBtn").textContent = t("analyze");
  if (!p) return;
  if (p.state === "error") { showErr($("#anaErr"), p.result); return; }
  if (p.state !== "done") return;
  state.scan = p.result;
  state.selected = new Set([p.result.newest]);
  state.primary = p.result.newest;
  if (p.result.identity) {
    if (!$("#name").value) $("#name").value = p.result.identity.name || "";
    if (!$("#email").value) $("#email").value = p.result.identity.email || "";
  }
  if (p.result.github) { state.gh = p.result.github; $("#ghUrl").value = source; renderGh(state.gh, $("#ghOut")); }
  renderScan();
  saveSettings();
};

function currentPatterns() { return $("#paths").value.split("\n").map((s) => s.trim()).filter(Boolean); }
function showErr(el, res) {
  const hint = res && res.code && T().hints[res.code] ? "\n\n" + T().hints[res.code] : "";
  el.textContent = (res ? res.error : "") + hint; el.classList.remove("hide");
}

function sevBadge(s) { return '<span class="badge b-' + s + '">' + esc(t("sev_" + s)) + "</span>"; }
function renderFindings(list, el) {
  if (!list.length) { el.innerHTML = '<div class="okbox">' + esc(t("clean_ok")) + "</div>"; return; }
  const order = { high: 0, medium: 1, low: 2, info: 3 };
  el.innerHTML = list.slice().sort((a, b) => order[a.severity] - order[b.severity]).map((f) => {
    const txt = (T().f[f.code] || I18N.en.f[f.code] || [f.code, ""]);
    const samples = f.samples && f.samples.length ? "<ul>" + f.samples.map((s) => "<li>" + esc(s) + "</li>").join("") + "</ul>" : "";
    return '<div class="find">' + sevBadge(f.severity) + "<b>" + esc(txt[0].replace("{n}", f.count)) + "</b>" +
      (txt[1] ? '<div class="mute small">' + esc(txt[1]) + "</div>" : "") + samples + "</div>";
  }).join("");
}

function renderScan() {
  const s = state.scan; if (!s) return;
  $("#scanOut").classList.remove("hide");
  const arc = $("#ringArc"), score = s.score;
  arc.style.strokeDashoffset = 264 - 264 * score / 100;
  arc.style.stroke = score >= 80 ? "#34d399" : score >= 50 ? "#fbbf24" : "#f87171";
  $("#ringTxt").textContent = score;
  const st = s.stats;
  $("#statsBox").innerHTML = [["s_commits", st.commits], ["s_branches", st.branches], ["s_tags", st.tags], ["s_merges", st.merges], ["s_authors", st.authors]]
    .map((x) => '<div class="stat"><b>' + x[1] + '</b><span class="mute small">' + esc(t(x[0])) + "</span></div>").join("");
  const d = $("#dirtyBox");
  if (s.dirty && s.dirty.count) {
    d.classList.remove("hide");
    d.innerHTML = "<b>" + esc(t("dirty_title")) + " (" + s.dirty.count + ")</b><div class='mute small'>" + esc(t("dirty_note")) +
      "</div><div class='path' style='margin-top:6px'>" + s.dirty.files.map(esc).join("<br>") + "</div>";
  } else d.classList.add("hide");
  renderFindings(s.findings, $("#findList"));
  renderBranches();
  $("#idTable").innerHTML = "<tr><th>" + esc(t("name")) + "</th><th>" + esc(t("email")) + "</th><th></th><th>#</th></tr>" +
    s.identities.map((i) => "<tr><td>" + esc(i.name) + "</td><td class='ltr'>" + esc(i.email) + "</td><td><span class='badge b-" +
      ({ you: "ok", ai: "high", bot: "medium", system: "info", human: "low" }[i.category]) + "'>" + esc(t("id_" + i.category)) + "</span></td><td>" + (i.authored + i.committed) + "</td></tr>").join("");
  const files = s.ai_files || [];
  $("#aiFilesCard").classList.toggle("hide", !files.length);
  $("#aiFilesList").innerHTML = files.map(esc).join("<br>");
}

function renderBranches() {
  const s = state.scan;
  const head = ["br_sel", "br_main", "br_name", "br_src", "br_date", "br_author", "br_commits", "br_rel", "br_flags"];
  let html = "<tr>" + head.map((h) => "<th>" + esc(t(h)) + "</th>").join("") + "</tr>";
  s.branches.forEach((b, i) => {
    const sel = state.selected.has(b.name);
    let rel = b.newest ? '<span class="badge b-ok">' + esc(t("br_newest")) + "</span>" :
      b.in_newest ? '<span class="mute">' + esc(t("br_contained")) + "</span>" : '<span class="ltr">+' + b.unique + " / -" + b.missing + "</span>";
    let flags = "";
    if (b.ai_name) flags += '<span class="badge b-high">' + esc(t("br_ai")) + "</span>";
    if (b.ai_commits) flags += '<span class="badge b-medium">' + esc(t("br_ai_commits", { n: b.ai_commits })) + "</span>";
    if (b.default) flags += '<span class="badge b-low">' + esc(t("br_default")) + "</span>";
    html += '<tr class="' + (b.newest ? "newest" : "") + '"><td><input type="checkbox" data-br="' + i + '" ' + (sel ? "checked" : "") + "></td>" +
      '<td><input type="radio" name="mainbr" data-main="' + i + '" ' + (state.primary === b.name ? "checked" : "") + (sel ? "" : " disabled") + "></td>" +
      "<td class='ltr brn'><b>" + esc(b.name) + "</b></td><td class='nw'>" + esc(t(b.kind === "local" ? "br_local" : "br_remote")) + "</td><td class='ltr nw'>" + esc(b.date) +
      "</td><td>" + esc(b.author) + "</td><td>" + b.commits + "</td><td>" + rel + "</td><td>" + flags + "</td></tr>";
  });
  $("#brTable").innerHTML = html;
  $$("#brTable [data-br]").forEach((c) => (c.onchange = () => {
    const name = s.branches[+c.dataset.br].name;
    if (c.checked) state.selected.add(name); else state.selected.delete(name);
    if (!state.selected.has(state.primary)) state.primary = state.selected.values().next().value || "";
    renderBranches();
  }));
  $$("#brTable [data-main]").forEach((r) => (r.onchange = () => { state.primary = s.branches[+r.dataset.main].name; }));
}
$("#selNewest").onclick = () => { if (!state.scan) return; state.selected = new Set([state.scan.newest]); state.primary = state.scan.newest; renderBranches(); };
$("#selNonAi").onclick = () => { if (!state.scan) return; state.selected = new Set(state.scan.branches.filter((b) => !b.ai_name).map((b) => b.name)); state.primary = state.selected.has(state.scan.newest) ? state.scan.newest : [...state.selected][0] || ""; renderBranches(); };
$("#selAll").onclick = () => { if (!state.scan) return; state.selected = new Set(state.scan.branches.map((b) => b.name)); renderBranches(); };
$("#selNone").onclick = () => { state.selected = new Set(); state.primary = ""; if (state.scan) renderBranches(); };
$("#toOptions").onclick = () => showTab("options");

/* ------------------------------------------------------------------ options */
const HIST = ["linear", "linear_drop", "full", "squash"];
function buildHistOptions() {
  $("#histOpts").innerHTML = HIST.map((h) => '<div class="opt ' + (state.hist === h ? "on" : "") + '" data-h="' + h + '"><input type="radio" name="hist" ' +
    (state.hist === h ? "checked" : "") + '><div><b>' + esc(t("h_" + h)) + '</b><span class="mute small">' + esc(t("h_" + h + "_d")) + "</span></div></div>").join("");
  $$("#histOpts .opt").forEach((o) => (o.onclick = () => { state.hist = o.dataset.h; buildHistOptions(); }));
  $$("#histOpts b").forEach((b, i) => { b.dataset.i18n = "h_" + HIST[i]; });
  addTips($("#histOpts"));
}
function refreshOptions() {
  const names = [...state.selected];
  $("#selSummary").innerHTML = names.length ? names.map((n) => '<span class="badge b-ok ltr">' + esc(n) + "</span>").join("") :
    '<div class="notice">' + esc(t("none_selected")) + "</div>";
  $("#primary").innerHTML = names.map((n) => '<option value="' + esc(n) + '"' + (n === state.primary ? " selected" : "") + ">" + esc(n) + "</option>").join("");
}
$("#primary").onchange = () => { state.primary = $("#primary").value; if (state.scan) renderBranches(); };
function repoNameFromUrl(u) { return (u || "").replace(/\/+$/, "").split(/[\/:]/).pop().replace(/\.git$/, ""); }
function updateRecreateLabels() { $("#delConfLabel").textContent = t("rc_type", { name: repoNameFromUrl($("#targetUrl").value) || "…" }); }
function syncPolicy() {
  const pol = document.querySelector("input[name=pol]:checked").value;
  $("#recreateBox").classList.toggle("hide", pol !== "recreate");
  $("#delConfBox").classList.toggle("hide", document.querySelector("input[name=rold]:checked").value !== "delete");
  updateRecreateLabels();
}
$$("input[name=pol], input[name=rold]").forEach((r) => (r.onchange = syncPolicy));
$("#targetUrl").oninput = updateRecreateLabels;
$("#cRetire").onchange = () => {
  $("#retireBox").classList.toggle("hide", !$("#cRetire").checked);
  if ($("#cRetire").checked && !$("#oldUrl").value && state.srcType === "remote") $("#oldUrl").value = $("#srcPath").value.trim();
};

/* ------------------------------------------------------------------ settings */
const FIELDS = { proxy: "#proxy", name: "#name", email: "#email", mergeMsg: "#mergeMsg", squashMsg: "#squashMsg", paths: "#paths", outDir: "#outDir", targetUrl: "#targetUrl" };
const CHECKS = { cCo: "#cCo", cAi: "#cAi", cFiles: "#cFiles", cEmpty: "#cEmpty", cTags: "#cTags", cBackup: "#cBackup", cPrivate: "#cPrivate" };
function saveSettings() {
  const d = { lang: LANG, hist: state.hist, srcType: state.srcType };
  for (const k in FIELDS) d[k] = $(FIELDS[k]).value;
  for (const k in CHECKS) d[k] = $(CHECKS[k]).checked;
  api().save_settings(d);
}
function loadSettings(d) {
  if (!d) return;
  for (const k in FIELDS) if (d[k] !== undefined && d[k] !== "") $(FIELDS[k]).value = d[k];
  for (const k in CHECKS) if (d[k] !== undefined) $(CHECKS[k]).checked = d[k];
  if (d.hist) state.hist = d.hist;
}

/* ------------------------------------------------------------------ run */
function buildSteps() {
  const keys = state.init ? state.init.steps : [];
  $("#stepList").innerHTML = keys.map((k, i) => '<li id="st' + i + '" class="' + ($("#st" + i) ? $("#st" + i).className : "") + '">' + (i + 1) + ". " + esc(T().steps[k]) + "</li>").join("");
}
function appendLog(ev) {
  const box = $("#logbox"), line = document.createElement("div");
  line.className = ev.level; line.textContent = ev.msg; box.appendChild(line); box.scrollTop = box.scrollHeight;
  if (box.childNodes.length > 1500) box.removeChild(box.firstChild);
}
function setStep(index, skipped) {
  const n = state.init.steps.length;
  for (let i = 0; i < n; i++) {
    const li = $("#st" + i); if (!li) continue;
    if (i < index) { if (!li.classList.contains("skip")) li.className = "done"; }
    else if (i === index) li.className = skipped ? "skip" : "cur";
  }
}

$("#startBtn").onclick = async () => {
  if (state.running) return;
  if (!state.selected.size) { toast(t("none_selected")); showTab("source"); return; }
  if (!$("#cConfirm").checked) { toast(t("need_confirm")); return; }
  const policy = document.querySelector("input[name=pol]:checked").value;
  const rold = document.querySelector("input[name=rold]:checked").value;
  if (policy === "recreate") {
    if (!$("#token").value.trim()) { toast(t("rc_need_token")); return; }
    if (rold === "delete" && $("#delConfirm").value.trim() !== repoNameFromUrl($("#targetUrl").value)) { toast(t("rc_need_name")); return; }
    if (!confirm(t("rc_warn"))) return;
  }
  if ((policy === "replace" || $("#cRetire").checked || $("#cWipe").checked) && !confirm(t("confirm"))) return;
  const params = {
    source_type: state.srcType, source: $("#srcPath").value.trim(), token: $("#token").value.trim(), proxy: $("#proxy").value.trim(),
    name: $("#name").value.trim(), email: $("#email").value.trim(),
    branches: [...state.selected], primary: state.primary || [...state.selected][0], rename_primary: $("#rename").value.trim(),
    history_mode: state.hist, merge_message: $("#mergeMsg").value, squash_message: $("#squashMsg").value,
    strip_coauthors: $("#cCo").checked, scrub_ai_text: $("#cAi").checked, strip_ai_files: $("#cFiles").checked,
    strip_paths: currentPatterns(), drop_empty: $("#cEmpty").checked, keep_tags: $("#cTags").checked,
    target_url: $("#targetUrl").value.trim(), target_policy: policy, recreate_old: rold, new_visibility: $("#newVis").value, create_missing: $("#cCreate").checked,
    create_private: $("#cPrivate").checked, dry_run: $("#cDry").checked, backup: $("#cBackup").checked,
    output_dir: $("#outDir").value.trim(), uncommitted: $("#unc").value, retire_old: $("#cRetire").checked,
    old_url: $("#oldUrl").value.trim(), wipe_local: $("#cWipe").checked, lang: LANG,
  };
  saveSettings();
  showTab("run");
  state.running = true; state.lastResult = null;
  $("#runResult").innerHTML = ""; $("#logbox").innerHTML = ""; $("#runBar").style.width = "0";
  $("#startBtn").disabled = true; $("#cancelBtn").classList.remove("hide");
  $("#runStatus").textContent = "…"; buildSteps();
  const n = state.init.steps.length;
  const p = await runJob("migrate", params, (ev) => {
    if (ev.t === "log") appendLog(ev);
    else if (ev.t === "step") { setStep(ev.index, ev.skipped); $("#runStatus").textContent = T().steps[ev.key] + (ev.skipped ? " (" + t("skipped") + ")" : ""); $("#runBar").style.width = ev.percent + "%"; }
    else if (ev.t === "sub" && ev.total) { const cur = $$("#stepList .cur")[0]; if (cur && cur.id === "st3") $("#runBar").style.width = ((3 + ev.done / ev.total) / n * 100) + "%"; }
  });
  state.running = false; $("#startBtn").disabled = false; $("#cancelBtn").classList.add("hide");
  if (!p) return;
  state.lastResult = { state: p.state, result: p.result };
  if (p.state === "done") { $("#runBar").style.width = "100%"; $$("#stepList li").forEach((li) => { if (!li.classList.contains("skip")) li.className = "done"; }); }
  renderResult(state.lastResult);
  loadHistory();
};
$("#cancelBtn").onclick = () => api().cancel();

function pathRow(label, path, folder) {
  if (!path) return "";
  return "<span>" + esc(t(label)) + '</span><span><span class="path">' + esc(path) + '</span> <button class="g sm" data-open="' + esc(path) + '">' + esc(t(folder ? "open_folder" : "open")) + "</button></span>";
}
function renderResult(r) {
  const box = $("#runResult"); let html = "";
  if (r.state === "done") {
    const x = r.result, st = x.stats || {};
    html += '<div class="okbox"><b>' + esc(t(x.dry_run ? "result_dry" : "result_ok")) + "</b></div><div class='card'><div class='kv'>" +
      pathRow("r_clone", x.clone, true) + pathRow("r_backup", x.backup, false) + pathRow("r_report", x.report, false) + pathRow("r_map", x.sha_map, false) + "</div>";
    const rows = [["st_in", st.commits_in], ["st_out", st.commits_out], ["st_conv", st.merges_converted], ["st_drop", st.merges_dropped], ["st_kept", st.merges_kept],
      ["st_side", st.side_commits_removed], ["st_empty", st.empty_dropped], ["st_tags", st.tags_kept], ["st_files", st.paths_removed_total || 0]];
    html += '<div class="stats" style="grid-template-columns:repeat(5,1fr)">' + rows.map((q) => '<div class="stat"><b>' + (q[1] || 0) + '</b><span class="mute small">' + esc(t(q[0])) + "</span></div>").join("") + "</div>";
    if (x.warnings && x.warnings.length) html += '<div class="notice"><b>' + esc(t("warnings")) + "</b><ul>" + x.warnings.map((w) => "<li>" + esc(w) + "</li>").join("") + "</ul></div>";
    html += "</div>";
  } else if (r.state === "cancelled") html += '<div class="notice">' + esc(t("result_cancel")) + "</div>";
  else {
    const res = r.result || {}; const hint = res.code && T().hints[res.code] ? T().hints[res.code] : "";
    html += '<div class="error"><b>' + esc(t("result_fail")) + "</b>\n" + esc(res.error || "") + "</div>" + (hint ? '<div class="notice">' + esc(hint) + "</div>" : "");
  }
  box.innerHTML = html;
  $$("[data-open]").forEach((b) => (b.onclick = () => api().open_path(b.dataset.open)));
}
async function loadHistory() {
  const init = await api().init(); state.init = init;
  const list = init.reports || [];
  $("#histList").innerHTML = list.length ? "<table>" + list.map((h) => "<tr><td class='ltr'>" + esc((h.date || "").replace("T", " ")) + "</td><td class='ltr'>" + esc(h.source) + "</td><td class='ltr'>" + esc(h.target || "—") +
    "</td><td><button class='g sm' data-open='" + esc(h.file) + "'>" + esc(t("open")) + "</button></td></tr>").join("") + "</table>" : '<span class="mute">' + esc(t("no_history")) + "</span>";
  $$("#histList [data-open]").forEach((b) => (b.onclick = () => api().open_path(b.dataset.open)));
}

/* ------------------------------------------------------------------ github audit */
function kv(rows) { return '<div class="kv">' + rows.map((r) => "<span>" + esc(r[0]) + "</span><span class='ltr'>" + esc(r[1] == null ? "—" : r[1]) + "</span>").join("") + "</div>"; }
function renderGh(g, el) {
  const r = g.repo, score = g.score;
  const col = score >= 80 ? "b-ok" : score >= 50 ? "b-medium" : "b-high";
  let html = '<div class="card"><h2>' + esc(t("gh_meta")) + ' <span class="badge ' + col + '">' + score + "/100</span></h2>" + kv([
    ["repo", r.full_name], ["visibility", r.private ? "private" : "public"], ["default", r.default_branch], ["stars / forks", r.stars + " / " + r.forks],
    ["issues", r.open_issues], ["size (KB)", r.size_kb], ["created", r.created], ["last push", r.pushed], ["license", r.license], ["archived", r.archived]]) + "</div>";
  html += '<div class="card"><h2>' + esc(t("findings")) + '</h2><div id="ghFind"></div></div>';
  if (g.contributors.length) html += '<div class="card"><h2>' + esc(t("gh_contrib")) + "</h2><table>" + g.contributors.map((c) => "<tr><td class='ltr'>" + esc(c.login) + "</td><td>" + c.contributions + "</td><td><span class='badge b-" + ({ ai: "high", bot: "medium", human: "info" }[c.type] || "info") + "'>" + esc(t("id_" + c.type)) + "</span></td></tr>").join("") + "</table></div>";
  if (g.collaborators.length) html += '<div class="card"><h2>' + esc(t("gh_collab")) + "</h2>" + g.collaborators.map((c) => "<span class='badge ltr'>" + esc(c.login) + (c.admin ? " (admin)" : "") + "</span>").join("") + "</div>";
  if (g.pulls.total) html += '<div class="card"><h2>' + esc(t("gh_prs")) + " (" + g.pulls.total + ")</h2>" + g.pulls.authors.map((a) => "<span class='badge ltr b-" + ({ ai: "high", bot: "medium", human: "info" }[a.type]) + "'>" + esc(a.login) + " × " + a.count + "</span>").join("") + "</div>";
  html += '<div class="card"><h2>' + esc(t("gh_br")) + " (" + g.branches.length + ")</h2><div class='path'>" + g.branches.map(esc).join("<br>") + "</div></div>";
  el.innerHTML = html; renderFindings(g.findings, $("#ghFind"));
}
$("#ghBtn").onclick = async () => {
  const url = $("#ghUrl").value.trim(); if (!url) return;
  $("#ghErr").classList.add("hide"); $("#ghBtn").disabled = true; $("#ghBtn").textContent = t("gh_wait");
  const p = await runJob("evaluate", { url, token: $("#token").value.trim(), proxy: $("#proxy").value.trim() });
  $("#ghBtn").disabled = false; $("#ghBtn").textContent = t("gh_run");
  if (!p) return;
  if (p.state === "error") { showErr($("#ghErr"), p.result); return; }
  state.gh = p.result; renderGh(state.gh, $("#ghOut"));
};

/* ------------------------------------------------------------------ lock down */
$("#lkBtn").onclick = async () => {
  const url = $("#lkUrl").value.trim();
  if (!url) return;
  if (!$("#lkConfirm").checked) { toast(t("need_confirm")); return; }
  const options = { private: $("#lkPrivate").checked, disable_issues: $("#lkIssues").checked, disable_wiki: $("#lkWiki").checked,
    disable_projects: $("#lkProjects").checked, interaction_limit: $("#lkLimit").checked, disable_dependabot: $("#lkDep").checked,
    remove_collaborators: $("#lkRemove").checked };
  $("#lkBtn").disabled = true;
  const p = await runJob("lockdown", { url, token: $("#token").value.trim(), proxy: $("#proxy").value.trim(), options });
  $("#lkBtn").disabled = false;
  if (!p) return;
  if (p.state === "error") { $("#lkOut").innerHTML = '<div class="error">' + esc(p.result.error) + "</div>"; return; }
  $("#lkOut").innerHTML = p.result.results.map((r) => '<div class="' + (r.ok ? "okbox" : "error") + '">' + (r.ok ? "✔ " : "✘ ") + esc(r.op) + (r.message ? " — " + esc(r.message) : "") + "</div>").join("");
};

/* ------------------------------------------------------------------ boot */
function showLogin(message) {
  $("#appShell").classList.add("app-locked");
  $("#loginOverlay").classList.remove("hide");
  if (message) { $("#loginStatus").textContent = message; $("#loginStatus").classList.remove("hide"); }
}
function unlockApp(user) {
  $("#loginOverlay").classList.add("hide");
  $("#appShell").classList.remove("app-locked");
  $("#accountChip").textContent = "GitHub · @" + (user.login || "connected");
  $("#loginToken").value = "";
}
$("#loginBtn").onclick = async () => {
  const token = $("#loginToken").value.trim();
  if (!token) { $("#loginStatus").textContent = LANG === "ar" ? "أدخل التوكن أولاً." : "Enter your token first."; $("#loginStatus").classList.remove("hide"); return; }
  const btn = $("#loginBtn"); btn.disabled = true; btn.textContent = LANG === "ar" ? "جارٍ التحقق من GitHub…" : "Verifying with GitHub…";
  const result = await api().login(token);
  btn.disabled = false; btn.textContent = t("login_submit");
  if (!result || !result.ok) { $("#loginStatus").textContent = result && result.error ? result.error : "Authentication failed."; $("#loginStatus").classList.remove("hide"); return; }
  $("#loginStatus").classList.add("hide"); unlockApp(result.user); toast(t("token_ok", {login:result.user.login}));
};
$("#loginToken").addEventListener("keydown", e => { if (e.key === "Enter") $("#loginBtn").click(); });
$("#toggleLoginToken").onclick = () => { const el=$("#loginToken"); const show=el.type === "password"; el.type=show?"text":"password"; $("#toggleLoginToken").textContent=show?(LANG==="ar"?"إخفاء":"Hide"):(LANG==="ar"?"إظهار":"Show"); };
$("#openTokenGuide").onclick = () => api().open_url("https://github.com/settings/tokens");
$("#loginLangBtn").onclick = () => { LANG = LANG === "ar" ? "en" : "ar"; try { localStorage.setItem("lang", LANG); } catch(e) {} applyLang(); $("#loginLangBtn").textContent=LANG === "ar" ? "EN" : "عربي"; };
$("#logoutBtn").onclick = async () => { const r=await api().logout(); if(!r.ok){toast(r.error);return;} showLogin(LANG === "ar" ? "تم تسجيل الخروج. أدخل توكن الحساب الجديد." : "Signed out. Enter a token to continue."); $("#loginToken").value=""; };
window.addEventListener("pywebviewready", async () => {
  const init = await api().init(); state.init = init;
  $("#ver").textContent = "v" + init.version;
  $("#gitChip").textContent = init.git || "git: not found";
  if (!init.git) $("#gitChip").style.color = "#f87171";
  $("#paths").value = init.ai_files.join("\n");
  if (init.identity.name) $("#name").value = init.identity.name;
  if (init.identity.email) $("#email").value = init.identity.email;
  loadSettings(init.settings);
  if (init.settings && init.settings.lang && !localStorage.getItem("lang")) LANG = init.settings.lang;
  applyLang();
  if (init.authenticated && init.auth_user) unlockApp(init.auth_user);
  else showLogin(init.auth_error || (LANG === "ar" ? "سجّل الدخول باستخدام GitHub للمتابعة." : "Sign in with GitHub to continue."));
  if (init.authenticated) loadHistory();
});
applyLang();

/* ------------------------------------------------------------------ repository manager */
let managerRepos = [];
function repoCard(r, index) {
  const tags = (r.tags || []).map(x => typeof x === "string" ? x : x.name);
  const title = r.full_name || r.name || r.path;
  const metrics = r.source === "github"
    ? `<span class="badge">★ ${r.stars || 0}</span><span class="badge">⑂ ${r.forks || 0}</span><span class="badge">${r.private ? "Private" : "Public"}</span><span class="badge">${r.tag_count || 0} tags</span>`
    : `<span class="badge">${r.commit_count || 0} commits</span><span class="badge">${r.branches || 0} branches</span><span class="badge">${r.tag_count || 0} tags</span>`;
  return `<article class="repo-card"><h3>${esc(title)}</h3><p>${esc(r.description || r.path || "No description")}</p><div class="repo-meta">${metrics}</div><div class="repo-meta">${tags.slice(0,6).map(x=>`<span class="badge b-ok">${esc(x)}</span>`).join("")}</div>${(r.recommendations||[]).length?`<p><b>Improve:</b> ${esc(r.recommendations[0])}</p>`:'<p class="mute">No initial improvement notes.</p>'}<button class="g sm" data-repo-open="${index}">Open repository</button></article>`;
}
function renderRepoList() {
  const el=$("#repoList"); $("#repoCount").textContent=managerRepos.length;
  el.innerHTML=managerRepos.length ? managerRepos.map(repoCard).join("") : '<span class="mute">No repositories loaded.</span>';
  $$('[data-repo-open]').forEach(b=>b.onclick=()=>openManagedRepo(managerRepos[Number(b.dataset.repoOpen)]));
}
function renderRepoDetails(d, source, repo) {
  if (!d.ok) { $("#repoDetails").innerHTML=`<div class="error">${esc(d.error)}</div>`; return; }
  let tags = d.tags || [];
  let releases = d.releases || [];
  let commits = d.commits || [];
  let recs = d.recommendations || [];
  if(source === "github") {
    const r=d.repo||{};
    recs=[];
    if(!r.description) recs.push("Add a concise repository description.");
    if(!r.topics || !r.topics.length) recs.push("Add relevant repository topics.");
    if(!r.license) recs.push("Add an appropriate LICENSE file if the project is public.");
    if(!tags.length) recs.push("Create a version tag such as v1.0.0 when a stable release is ready.");
    $("#repoDetails").innerHTML=`<div class="card"><h2>${esc(r.full_name || repo.name)} — Overview</h2><div class="stats"><div class="stat"><b>${r.stargazers_count||0}</b><span>Stars</span></div><div class="stat"><b>${r.forks_count||0}</b><span>Forks</span></div><div class="stat"><b>${(d.branches||[]).length}</b><span>Branches</span></div><div class="stat"><b>${tags.length}</b><span>Tags</span></div><div class="stat"><b>${releases.length}</b><span>Releases</span></div></div><h3>Tags</h3><div class="repo-meta">${tags.map(t=>`<span class="badge b-ok">${esc(t.name)}</span>`).join("")||"No tags"}</div><h3>Releases</h3><ul>${releases.map(x=>`<li><a href="${esc(x.url)}" target="_blank">${esc(x.name)} (${esc(x.tag)})</a></li>`).join("")||"<li>No releases</li>"}</ul><h3>Branches</h3><div class="repo-meta">${(d.branches||[]).map(x=>`<span class="badge">${esc(x.name)}</span>`).join("")}</div><h3>Latest commits</h3>${commits.slice(0,20).map(c=>`<div class="commit-row"><code>${esc((c.sha||"").slice(0,8))}</code><span>${esc(c.message)}</span><span class="mute small">${esc(c.date||"")}</span></div>`).join("")}</div><div class="card"><h2>Improvement plan</h2>${recs.length?`<ul>${recs.map(x=>`<li>${esc(x)}</li>`).join("")}</ul>`:"<span class='okbox'>No obvious metadata gaps detected.</span>"}</div>`;
  } else {
    $("#repoDetails").innerHTML=`<div class="card"><h2>${esc(d.name)} — Local Git history</h2><div class="stats"><div class="stat"><b>${d.commit_count||0}</b><span>Commits</span></div><div class="stat"><b>${d.branches||0}</b><span>Branches</span></div><div class="stat"><b>${tags.length}</b><span>Tags</span></div></div><h3>Tags</h3><div class="repo-meta">${tags.map(t=>`<span class="badge b-ok">${esc(t)}</span>`).join("")||"No tags"}</div><h3>Commit history</h3>${commits.slice(0,100).map(c=>`<div class="commit-row"><code>${esc(c.sha.slice(0,8))}</code><span class="grow">${esc(c.message)}</span><span class="mute small">${esc(c.commit_date)}</span><button class="g sm" data-show-diff="${esc(c.sha)}">Diff</button></div>`).join("")}</div><div class="card"><h2>Improvement plan</h2><ul>${recs.map(x=>`<li>${esc(x)}</li>`).join("")||"<li>No obvious gaps detected.</li>"}</ul></div>`;
    $$('[data-show-diff]').forEach(b=>b.onclick=async()=>{const out=await api().local_commit_diff(d.path,b.dataset.showDiff);if(!out.ok){toast(out.error);return;}const w=window.open("","_blank","width=1100,height=750");if(w){w.document.write(`<pre style="white-space:pre-wrap;font:12px Consolas;background:#0b1020;color:#e6ebf7;padding:18px">${esc(out.diff)}</pre>`);w.document.close();}});
  }
}
async function openManagedRepo(r) {
  $("#repoDetails").innerHTML='<div class="card">Loading repository details…</div>';
  const d = r.source === "github" ? await api().repository_details("github",$("#token").value.trim(),r.full_name.split("/")[0],r.full_name.split("/")[1],"") : await api().repository_details("local","","","",r.path);
  renderRepoDetails(d,r.source,r);
}
$("#browseLocalRepo").onclick=async()=>{const p=await api().browse();if(p)$("#localRepoPath").value=p;};
$("#loadRepos").onclick=async()=>{
  const btn=$("#loadRepos");btn.disabled=true;$("#managerError").classList.add("hide");
  const path=$("#localRepoPath").value.trim();
  const res=await api().list_repositories($("#token").value.trim(),path?[path]:[]);
  btn.disabled=false;
  if(!res.ok){$("#managerError").textContent=res.error;$("#managerError").classList.remove("hide");return;}
  managerRepos=[...(res.github||[]),...(res.local||[])];renderRepoList();
  if(res.errors&&res.errors.length)toast(res.errors.map(x=>x.path+": "+x.error).join("\n"));
  toast(`Loaded ${managerRepos.length} repositories for ${res.login}.`);
};
