/* Developer: Yusuf Al-Hamzi (email not supplied). Repo Migrator UI. */
/* Talks to Python through window.pywebview.api; long jobs are polled. */
let LANG = (function () { try { return localStorage.getItem("lang") || "ar"; } catch (e) { return "ar"; } })();
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const api = () => window.pywebview.api;
const state = { init: null, scan: null, selected: new Set(), primary: "", srcType: "local", hist: "linear",
                gh: null, running: false, lastResult: null, githubLogin: "" };
let managerRepos = [];
let selectedMergePaths = new Set();
let selectedCleanupNames = new Set();
let lastMergePreview = null;
let lastCleanupPlan = null;
let activeManagedRepo = null;
let activeManagedDetails = null;
let activeQuality = null;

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
  $$("[data-i18n-placeholder]").forEach((el) => (el.placeholder = t(el.dataset.i18nPlaceholder)));
  $$("[data-i18n-aria-label]").forEach((el) => el.setAttribute("aria-label", t(el.dataset.i18nAriaLabel)));
  $("#langBtn").textContent = LANG === "ar" ? "EN" : "عربي";
  $("#srcLabel").textContent = t(state.srcType === "local" ? "src_path" : "src_url");
  $("#lkManual").innerHTML = T().lk_manual_list.map((x) => "<li>" + esc(x) + "</li>").join("");
  buildHistOptions(); buildSteps(); updateRecreateLabels();
  if (state.scan) renderScan();
  if (state.gh) renderGh(state.gh, $("#ghOut"));
  if (state.lastResult) renderResult(state.lastResult);
  updateDashboardStats(); renderRepoList();
  if (state.init && state.init.mother_panel) renderMotherPanelAdmin(state.init.mother_panel);
  if (lastMergePreview) renderMergePreview(lastMergePreview);
  if (lastCleanupPlan) renderCleanupPreview(lastCleanupPlan);
  if (activeManagedRepo && activeManagedDetails && activeManagedDetails.ok) {
    const tagText = $("#repoTagInput") ? $("#repoTagInput").value : "";
    const tagMode = $("#repoTagKind") ? $("#repoTagKind").value : "git";
    const tagFeedback = $("#tagFeedback") ? $("#tagFeedback").innerHTML : "";
    renderRepoDetails(activeManagedDetails, activeManagedRepo.source, activeManagedRepo);
    if ($("#repoTagInput")) $("#repoTagInput").value = tagText;
    if ($("#repoTagKind")) { $("#repoTagKind").value = tagMode; updateTagMode(); }
    if ($("#tagFeedback")) $("#tagFeedback").innerHTML = tagFeedback;
    if (activeQuality) renderQualityReport(activeQuality);
  }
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
function renderMotherPanelAdmin(info) {
  const connected = !!info.connected;
  $("#motherAdminState").textContent = connected ? t("mother_admin_connected") : t("mother_admin_pending");
  $("#motherAdminState").className = "badge " + (connected ? "b-ok" : "b-medium");
  $("#motherAdminApiBase").textContent = info.api_base_configured ? t("mother_admin_yes") : t("mother_admin_no");
  $("#motherAdminTokenProvider").textContent = info.app_token_provider_configured ? t("mother_admin_yes") : t("mother_admin_no");
  $("#motherAdminConnection").textContent = info.message || t("mother_admin_not_configured");
  $("#motherAdminMetrics").innerHTML = ["users", "downloads", "licenses", "ratings"].map((key) =>
    '<div class="stat"><b>—</b><small>' + esc(t("mother_admin_metric_" + key)) + '</small></div>').join("");
  $("#motherAdminSiblings").innerHTML = '<div class="empty-state">' + esc(t("mother_admin_siblings_pending")) + '</div>';
}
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
  await loadRepositories();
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
  if (init.identity.name) { $("#name").value = init.identity.name; $("#mergeName").value = init.identity.name; }
  if (init.identity.email) { $("#email").value = init.identity.email; $("#mergeEmail").value = init.identity.email; }
  loadSettings(init.settings);
  renderMotherPanelAdmin(init.mother_panel || {});
  if (init.settings && init.settings.lang && !localStorage.getItem("lang")) LANG = init.settings.lang;
  applyLang();
  if (init.authenticated && init.auth_user) unlockApp(init.auth_user);
  else showLogin(init.auth_error || (LANG === "ar" ? "سجّل الدخول باستخدام GitHub للمتابعة." : "Sign in with GitHub to continue."));
  if (init.authenticated) { loadHistory(); await loadRepositories(); }
});
applyLang();

/* ------------------------------------------------------------------ repository manager */
function repoTagNames(repo) {
  return (repo && repo.tags || []).map((tag) => typeof tag === "string" ? tag : tag.name).filter(Boolean);
}
function tagMarkup(tags) {
  const names = (tags || []).map((tag) => typeof tag === "string" ? tag : tag.name).filter(Boolean);
  return names.length ? names.map((name) => '<span class="badge b-ok">' + esc(name) + '</span>').join("") :
    '<span class="mute small">' + esc(t("manager_no_tags")) + "</span>";
}
function topicMarkup(topics) {
  return topics && topics.length ? topics.map((name) => '<span class="badge b-info">' + esc(name) + '</span>').join("") :
    '<span class="mute small">' + esc(t("manager_no_topics")) + "</span>";
}
function repoCard(r, index) {
  const tags = repoTagNames(r);
  const topics = r.topics || [];
  const title = r.full_name || r.name || r.path;
  const isGithub = r.source === "github";
  const sourceChip = '<span class="repo-source ' + (isGithub ? "remote" : "local") + '">' +
    (isGithub ? "GitHub" : esc(t("manager_filter_local"))) + '</span>';
  const metrics = isGithub
    ? '<span class="badge">★ ' + (r.stars || 0) + " " + esc(t("manager_stars")) + '</span>' +
      '<span class="badge">⑂ ' + (r.forks || 0) + " " + esc(t("manager_forks")) + '</span>' +
      '<span class="badge">' + esc(r.private ? t("manager_private") : t("manager_public")) + '</span>' +
      (r.archived ? '<span class="badge b-medium">' + esc(t("manager_archived")) + '</span>' : '') +
      '<span class="badge">' + (r.tag_count == null ? "—" : r.tag_count) + " " + esc(t("manager_tags")) + '</span>'
    : '<span class="badge">' + (r.commit_count || 0) + " " + esc(t("manager_commits")) + '</span>' +
      '<span class="badge">' + (r.branches || 0) + " " + esc(t("manager_branches")) + '</span>' +
      '<span class="badge">' + (r.tag_count || 0) + " " + esc(t("manager_tags")) + '</span>';
  const description = r.description || (isGithub ? t("manager_no_description") : r.path || t("manager_no_description"));
  const recommendation = (r.recommendations || [])[0];
  const ownerName = r.owner || String(r.full_name || "").split("/")[0];
  const cleanupAllowed = isGithub && state.githubLogin && ownerName.toLowerCase() === state.githubLogin.toLowerCase() && r.permissions_admin !== false;
  const selector = isGithub
    ? (cleanupAllowed ? '<label class="repo-select"><input type="checkbox" data-clean-select="' + index + '" ' + (selectedCleanupNames.has(r.full_name) ? "checked" : "") + '><span>' + esc(t("cleanup_select_repo")) + '</span></label>' : '<span class="repo-select repo-select-muted">' + esc(t("cleanup_owned_only")) + '</span>')
    : '<label class="repo-select"><input type="checkbox" data-merge-select="' + index + '" ' + (selectedMergePaths.has(r.path) ? "checked" : "") + '><span>' + esc(t("merge_select_repo")) + '</span></label>';
  const topicMarkupHtml = topics.slice(0, 3).map((name) => '<span class="badge b-info">' + esc(name) + '</span>').join("");
  const tagMarkupHtml = tags.slice(0, 3).map((name) => '<span class="badge b-ok">' + esc(name) + '</span>').join("");
  const urlButton = isGithub && r.url ? '<button class="g sm" data-repo-url="' + index + '">' + esc(t("manager_view_github")) + '</button>' : "";
  return '<article class="repo-card"><div class="repo-card-top">' + sourceChip + selector + '</div>' +
    '<h3>' + esc(title) + '</h3><p class="repo-description">' + esc(description) + '</p>' +
    '<div class="repo-meta">' + metrics + '</div>' +
    ((tagMarkupHtml || topicMarkupHtml) ? '<div class="repo-meta repo-tags">' + tagMarkupHtml + topicMarkupHtml + '</div>' : '') +
    (recommendation ? '<p class="repo-recommendation"><b>' + esc(t("manager_improvement")) + ':</b> ' + esc(recommendation) + '</p>' : "") +
    '<div class="repo-actions"><button class="g sm" data-repo-open="' + index + '">' + esc(t("manager_open")) + '</button>' +
    '<button class="g sm" data-repo-quality="' + index + '">' + esc(t("manager_quality_quick")) + '</button>' +
    (!isGithub ? '<button class="g sm" data-project-compress="' + index + '">' + esc(t("exchange_compress")) + '</button>' +
      '<button class="g sm" data-project-compress-images="' + index + '">' + esc(t("exchange_compress_images")) + '</button>' +
      '<button class="g sm" data-project-import="' + index + '">' + esc(t("exchange_import")) + '</button>' : '') +
    urlButton + '</div></article>';
}
async function createExchangePackage(repo, withImages) {
  const result = await api().create_project_package(repo.path, !!withImages);
  if (!result || result.cancelled) return;
  if (!result.ok) { toast(result.error || "Package creation failed."); return; }
  const excluded = (result.excluded || []).map((item) => "• " + item.path + " — " + item.reason).join("\n");
  alert(t("exchange_created") + "\n" + result.path + "\n" + t("exchange_size") + ": " +
    result.size_before + " → " + result.size_after + " bytes (" + result.savings_percent + "% saved)" +
    (excluded ? "\n\n" + t("exchange_excluded") + "\n" + excluded : ""));
}
function offerExchangeRollback(backupPath, repoPath) {
  const panel = $("#exchangeRollbackPanel");
  panel.innerHTML = '<div class="card exchange-rollback"><span>' + esc(t("exchange_rollback_available")) + ' <code dir="ltr">' + esc(backupPath) + '</code></span> ' +
    '<button class="g sm" id="exchangeRollbackButton">' + esc(t("exchange_rollback_action")) + '</button></div>';
  $("#exchangeRollbackButton").onclick = async () => {
    if (!confirm(t("exchange_rollback_confirm"))) return;
    const result = await api().rollback_project_package(backupPath, repoPath);
    if (!result || !result.ok) { toast(result && result.error || "Rollback failed."); return; }
    panel.innerHTML = '<div class="okbox">' + esc(t("exchange_rollback_done")) + '</div>';
  };
}
async function importExchangePackage(repo) {
  const preview = await api().choose_and_inspect_package(repo.path);
  if (!preview || preview.cancelled) return;
  if (!preview.ok) { toast(preview.error || "Package validation failed."); return; }
  const changes = preview.changes || [];
  const summary = changes.map((row) => row.status + "  " + row.path +
    (row.action === "placeholder" ? " — " + (row.decision || "placeholder") : "")).join("\n");
  const promptText = t("exchange_review") + "\n\n" + (summary || t("exchange_no_changes")) +
    "\n\n" + t("exchange_apply_prompt");
  if (!confirm(promptText)) return;
  const imagesAvailable = preview.manifest && preview.manifest.package && preview.manifest.package.type === "with_images" &&
    changes.some((row) => row.image && ["add", "update", "conflict"].includes(row.status));
  const includeImages = imagesAvailable && confirm(t("exchange_images_prompt"));
  const deletions = changes.filter((row) => row.action === "delete" && ["delete", "conflict"].includes(row.status)).map((row) => row.path);
  const approvedDeletes = deletions.length && confirm(t("exchange_delete_prompt") + "\n" + deletions.join("\n")) ? deletions : [];
  const conflicts = changes.filter((row) => row.status === "conflict" && (!row.image || includeImages)).map((row) => row.path);
  const approvedConflicts = conflicts.length && confirm(t("exchange_conflict_prompt") + "\n" + conflicts.join("\n")) ? conflicts : [];
  const applied = await api().apply_project_package(preview.package_path, repo.path, includeImages, approvedDeletes, approvedConflicts);
  if (!applied || !applied.ok) { toast(applied && applied.error || "Import failed."); return; }
  offerExchangeRollback(applied.backup, repo.path);
  alert(t("exchange_applied") + "\n" + (applied.applied || []).join("\n") +
    (applied.skipped_conflicts && applied.skipped_conflicts.length ? "\n\n" + t("exchange_conflicts_skipped") + "\n" + applied.skipped_conflicts.join("\n") : "") +
    "\n\n" + t("exchange_rollback") + ": " + applied.backup + "\n" + t("exchange_git_status") + "\n" + (applied.git_status || ""));
}
function visibleRepoRows() {
  const query = $("#repoSearch") ? $("#repoSearch").value.trim().toLocaleLowerCase() : "";
  const source = $("#repoSourceFilter") ? $("#repoSourceFilter").value : "all";
  const sort = $("#repoSort") ? $("#repoSort").value : "updated";
  const rows = managerRepos.map((repo, index) => ({ repo, index })).filter(({ repo }) => {
    if (source !== "all" && repo.source !== source) return false;
    const haystack = [repo.full_name, repo.name, repo.description, repo.path, repo.language].join(" ").toLocaleLowerCase();
    return !query || haystack.includes(query);
  });
  rows.sort((a, b) => {
    if (sort === "stars") return Number(b.repo.stars || 0) - Number(a.repo.stars || 0);
    if (sort === "name") return String(a.repo.full_name || a.repo.name || a.repo.path).localeCompare(
      String(b.repo.full_name || b.repo.name || b.repo.path), LANG === "ar" ? "ar" : "en");
    const dateOf = (r) => Date.parse(r.updated_at || (r.last_commit && r.last_commit.date) || "") || 0;
    return dateOf(b.repo) - dateOf(a.repo);
  });
  return rows;
}
function updateDashboardStats() {
  const remote = managerRepos.filter((repo) => repo.source === "github");
  const local = managerRepos.filter((repo) => repo.source === "local");
  const privateCount = remote.filter((repo) => repo.private).length;
  const el = $("#dashboardStats");
  if (!el) return;
  el.innerHTML = [
    [managerRepos.length, "dashboard_total", "stat-purple"],
    [remote.length, "dashboard_remote", "stat-blue"],
    [local.length, "dashboard_local", "stat-green"],
    [privateCount, "dashboard_private", "stat-amber"],
  ].map(([value, label, tone]) => '<div class="dashboard-stat ' + tone + '"><span class="stat-mark"></span><div><b>' +
    esc(value) + '</b><small>' + esc(t(label)) + '</small></div></div>').join("");
}
function updateSelectionCounts() {
  const mergeCount = managerRepos.filter((repo) => repo.source === "local" && selectedMergePaths.has(repo.path)).length;
  const cleanupCount = managerRepos.filter((repo) => repo.source === "github" && selectedCleanupNames.has(repo.full_name)).length;
  $("#mergeSelectionCount").textContent = mergeCount ? t("merge_selected", { n: mergeCount }) : t("merge_select_hint");
  $("#cleanupSelectionCount").textContent = cleanupCount ? t("cleanup_selected", { n: cleanupCount }) : t("cleanup_select_hint");
}
function renderRepoList() {
  const el = $("#repoList");
  if (!el) return;
  const visible = visibleRepoRows();
  $("#repoCount").textContent = managerRepos.length ? (visible.length + " / " + managerRepos.length) : "0";
  if (!managerRepos.length) {
    el.innerHTML = '<div class="empty-state"><span class="empty-mark">⌂</span><b>' + esc(t("manager_no_repos")) + '</b><span>' + esc(t("manager_empty_hint")) + '</span></div>';
  } else if (!visible.length) {
    el.innerHTML = '<div class="empty-state"><b>' + esc(t("manager_no_matches")) + '</b></div>';
  } else {
    el.innerHTML = visible.map(({ repo, index }) => repoCard(repo, index)).join("");
  }
  $$("#repoList [data-repo-open]").forEach((button) => {
    button.onclick = () => openManagedRepo(managerRepos[Number(button.dataset.repoOpen)]);
  });
  $$("#repoList [data-repo-quality]").forEach((button) => {
    button.onclick = () => openManagedRepo(managerRepos[Number(button.dataset.repoQuality)], true);
  });
  $$("#repoList [data-repo-url]").forEach((button) => {
    button.onclick = () => api().open_url(managerRepos[Number(button.dataset.repoUrl)].url);
  });
  $$("#repoList [data-project-compress]").forEach((button) => {
    button.onclick = () => createExchangePackage(managerRepos[Number(button.dataset.projectCompress)], false);
  });
  $$("#repoList [data-project-compress-images]").forEach((button) => {
    button.onclick = () => createExchangePackage(managerRepos[Number(button.dataset.projectCompressImages)], true);
  });
  $$("#repoList [data-project-import]").forEach((button) => {
    button.onclick = () => importExchangePackage(managerRepos[Number(button.dataset.projectImport)]);
  });
  $$("#repoList .repo-card").forEach((card) => {
    card.oncontextmenu = (event) => {
      const localButton = card.querySelector("[data-repo-open]");
      if (!localButton) return;
      event.preventDefault();
      const index = Number(localButton.dataset.repoOpen), repo = managerRepos[index];
      if (!repo || repo.source !== "local") return;
      const choice = prompt(t("exchange_context_menu") + "\n1. " + t("manager_open") + "\n2. " +
        t("exchange_compress") + "\n3. " + t("exchange_compress_images"), "1");
      if (choice === "1") openManagedRepo(repo);
      else if (choice === "2") createExchangePackage(repo, false);
      else if (choice === "3") createExchangePackage(repo, true);
    };
  });
  $$("#repoList [data-merge-select]").forEach((checkbox) => {
    checkbox.onchange = () => {
      const repo = managerRepos[Number(checkbox.dataset.mergeSelect)];
      if (checkbox.checked) selectedMergePaths.add(repo.path); else selectedMergePaths.delete(repo.path);
      lastMergePreview = null; $("#mergeFeedback").innerHTML = ""; updateSelectionCounts();
    };
  });
  $$("#repoList [data-clean-select]").forEach((checkbox) => {
    checkbox.onchange = () => {
      const repo = managerRepos[Number(checkbox.dataset.cleanSelect)];
      if (checkbox.checked) selectedCleanupNames.add(repo.full_name); else selectedCleanupNames.delete(repo.full_name);
      lastCleanupPlan = null; $("#cleanupPreview").innerHTML = ""; updateSelectionCounts();
    };
  });
  updateSelectionCounts();
}
function statMarkup(value, label) {
  return '<div class="stat"><b>' + esc(value == null ? 0 : value) + '</b><span>' + esc(label) + '</span></div>';
}
function renderRepoDetails(d, source, repo) {
  if (!d.ok) {
    activeManagedDetails = d;
    $("#repoDetails").innerHTML = '<div class="error">' + esc(d.error) + '</div>';
    return;
  }
  activeManagedDetails = d;
  const tags = d.tags || [];
  const releases = d.releases || [];
  const commits = d.commits || [];
  let overview = "";
  let improvement = (d.recommendations || []).slice();

  if (source === "github") {
    const info = d.repo || {};
    if (!info.description) improvement.push("Add a concise repository description.");
    if (!info.homepage) improvement.push("Add a project homepage when one exists.");
    if (!info.topics || !info.topics.length) improvement.push("Add relevant repository topics.");
    if (!info.license) improvement.push("Add an appropriate LICENSE file if the project is public.");
    if (!tags.length) improvement.push("Create a version tag such as v1.0.0 when a stable release is ready.");
    const releaseRows = releases.map((release) => {
      const label = (release.name || release.tag || "") + (release.tag ? " (" + release.tag + ")" : "");
      const url = String(release.url || "");
      return '<li>' + (/^https:\/\//i.test(url) ? '<a href="' + esc(url) + '" target="_blank" rel="noreferrer">' + esc(label) + '</a>' : esc(label)) + '</li>';
    }).join("") || '<li>' + esc(t("manager_no_releases")) + '</li>';
    overview = '<div class="card"><h2>' + esc(info.full_name || repo.name) + ' — ' + esc(t("manager_overview")) + '</h2>' +
      '<div class="stats">' + statMarkup(info.stargazers_count || 0, t("manager_stars")) +
      statMarkup(info.forks_count || 0, t("manager_forks")) + statMarkup((d.branches || []).length, t("manager_branches")) +
      statMarkup(tags.length, t("manager_tags")) + statMarkup(releases.length, t("manager_releases")) + '</div>' +
      '<h3>' + esc(t("manager_tags")) + '</h3><div class="repo-meta" id="managedTagList">' + tagMarkup(tags) + '</div>' +
      '<h3>' + esc(t("manager_topics")) + '</h3><div class="repo-meta" id="managedTopicList">' + topicMarkup(info.topics || []) + '</div>' +
      '<h3>' + esc(t("manager_releases")) + '</h3><ul>' + releaseRows + '</ul>' +
      '<h3>' + esc(t("manager_branches")) + '</h3><div class="repo-meta">' +
      (d.branches || []).map((branch) => '<span class="badge">' + esc(branch.name) + '</span>').join("") + '</div>' +
      '<h3>' + esc(t("manager_latest_commits")) + '</h3>' +
      commits.slice(0, 20).map((commit) => '<div class="commit-row"><code>' + esc((commit.sha || "").slice(0, 8)) + '</code>' +
        '<span class="grow">' + esc(commit.message || "") + '</span><span class="mute small">' + esc(commit.date || "") + '</span></div>').join("") +
      '</div>';
  } else {
    overview = '<div class="card"><h2>' + esc(d.name) + ' — ' + esc(t("manager_local_history")) + '</h2>' +
      '<div class="stats">' + statMarkup(d.commit_count || 0, t("manager_commits")) +
      statMarkup(d.branches || 0, t("manager_branches")) + statMarkup(tags.length, t("manager_tags")) + '</div>' +
      '<h3>' + esc(t("manager_tags")) + '</h3><div class="repo-meta" id="managedTagList">' + tagMarkup(tags) + '</div>' +
      '<h3>' + esc(t("manager_latest_commits")) + '</h3>' +
      commits.slice(0, 100).map((commit) => '<div class="commit-row"><code>' + esc((commit.sha || "").slice(0, 8)) + '</code>' +
        '<span class="grow">' + esc(commit.message || "") + '</span><span class="mute small">' + esc(commit.commit_date || "") + '</span>' +
        '<button class="g sm" data-show-diff="' + esc(commit.sha || "") + '">Diff</button></div>').join("") + '</div>';
  }
  const improvementPanel = '<div class="card"><h2>' + esc(t("manager_improvement")) + '</h2>' +
    (improvement.length ? '<ul>' + improvement.map((item) => '<li>' + esc(item) + '</li>').join("") + '</ul>' :
      '<div class="okbox">' + esc(t("manager_no_gaps")) + '</div>') + '</div>';
  const qualityPanel = '<div class="card"><div class="row"><h2 class="grow">' + esc(t("quality_title")) + '</h2>' +
    '<button class="b" id="qualityScanBtn">' + esc(t("quality_scan")) + '</button></div>' +
    '<div id="qualityResult"><div class="mute small">' + esc(t("quality_no_result")) + '</div></div></div>';
  const topicOption = source === "github" ? '<option value="topic">' + esc(t("tags_kind_topic")) + '</option>' : "";
  const tagPanel = '<div class="card tag-editor"><h2>' + esc(t("tags_title")) + '</h2>' +
    '<p class="mute small">' + esc(t("tags_note")) + '</p>' +
    '<label class="f" for="repoTagKind">' + esc(t("tags_kind")) + '</label>' +
    '<select id="repoTagKind"><option value="git">' + esc(t("tags_kind_git")) + '</option>' + topicOption + '</select>' +
    '<p class="mute small tag-note" id="repoTagNote"></p>' +
    '<textarea id="repoTagInput" spellcheck="false" placeholder="' + esc(t("tags_placeholder")) + '"></textarea>' +
    '<div class="row" style="margin-top:9px;flex-wrap:wrap"><input id="repoTagFile" class="tag-file" type="file" accept=".txt,text/plain">' +
    '<button class="g" id="importRepoTags">' + esc(t("tags_import")) + '</button>' +
    '<button class="b" id="addRepoTags">' + esc(t("tags_add")) + '</button></div>' +
    '<div id="tagFeedback" class="tag-feedback"></div></div>';

  $("#repoDetails").innerHTML = qualityPanel + overview + improvementPanel + tagPanel;
  if (activeQuality && activeQuality.name === (d.repo && d.repo.full_name || d.name)) renderQualityReport(activeQuality);
  $("#qualityScanBtn").onclick = runManagedQuality;
  $("#importRepoTags").onclick = () => $("#repoTagFile").click();
  $("#repoTagFile").onchange = async (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    try {
      const value = typeof file.text === "function" ? await file.text() : await readTextFile(file);
      $("#repoTagInput").value = value;
      toast(t("tags_file_loaded"));
    } catch (_error) {
      toast(t("tags_file_error"));
    } finally {
      event.target.value = "";
    }
  };
  $("#repoTagKind").onchange = updateTagMode;
  updateTagMode();
  $("#addRepoTags").onclick = addManagedTags;
  $$("#repoDetails [data-show-diff]").forEach((button) => {
    button.onclick = async () => {
      const result = await api().local_commit_diff(d.path, button.dataset.showDiff);
      if (!result.ok) { toast(result.error); return; }
      const view = window.open("", "_blank", "width=1100,height=750");
      if (view) {
        view.document.write('<pre style="white-space:pre-wrap;font:12px Consolas;background:#0b1020;color:#e6ebf7;padding:18px">' + esc(result.diff) + '</pre>');
        view.document.close();
      }
    };
  });
}
function readTextFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error("File read failed"));
    reader.readAsText(file);
  });
}
function updateTagMode() {
  const mode = $("#repoTagKind") ? $("#repoTagKind").value : "git";
  const note = $("#repoTagNote");
  const button = $("#addRepoTags");
  if (note) note.textContent = t(mode === "topic" ? "tags_topic_note" : "tags_git_note");
  if (button) button.textContent = t(mode === "topic" ? "tags_topic_add" : "tags_add");
  if ($("#repoTagInput")) $("#repoTagInput").placeholder = t(mode === "topic" ? "topics_placeholder" : "tags_placeholder");
}
function renderQualityReport(report) {
  const output = $("#qualityResult");
  if (!output || !report) return;
  const counts = report.summary || {};
  const score = Number(report.score || 0);
  const color = score >= 80 ? "var(--ok)" : score >= 50 ? "var(--warn)" : "var(--bad)";
  const summary = '<div class="quality-summary"><div class="quality-score" style="border-color:' + color + '"><strong>' +
    esc(score) + '</strong><span>/ 100</span></div><div><b>' + esc(t("quality_score")) + '</b><p class="mute small">' +
    esc(t("quality_pass", { n: counts.pass || 0 })) + ' · ' + esc(t("quality_coverage", { n: report.coverage || 0 })) + '</p></div></div>';
  const style = { pass: "b-ok", warning: "b-medium", fail: "b-high", unknown: "b-info", info: "b-info" };
  const rows = (report.checks || []).map((check) => {
    const details = [check.detail, check.points == null ? "" : check.points + "/" + check.weight].filter(Boolean).join(" · ");
    const adviceMap = T().quality_advice || I18N.en.quality_advice;
    const advice = ["fail", "warning"].includes(check.status) ? adviceMap[check.key] || "" : "";
    return '<div class="quality-row"><span class="badge ' + (style[check.status] || "b-info") + '">' +
      esc(t("quality_status_" + check.status)) + '</span><b>' + esc(t("quality_" + check.key)) + '</b>' +
      (details ? '<small>' + esc(details) + '</small>' : '') +
      (advice ? '<small class="quality-advice">' + esc(advice) + '</small>' : '') + '</div>';
  }).join("");
  output.innerHTML = summary + '<div class="quality-list">' + rows + '</div>';
}
async function runManagedQuality() {
  if (!activeManagedRepo) return;
  const target = activeManagedRepo;
  const button = $("#qualityScanBtn");
  if (button) { button.disabled = true; button.textContent = t("quality_scanning"); }
  $("#qualityResult").innerHTML = '<div class="mute small">' + esc(t("quality_scanning")) + '</div>';
  try {
    const fullName = target.full_name || "";
    const parts = fullName.split("/");
    const result = await api().repository_quality(target.source, $("#token").value.trim(),
      parts[0] || "", parts[1] || "", target.path || "");
    if (activeManagedRepo !== target) return;
    if (!result || !result.ok) {
      activeQuality = null;
      $("#qualityResult").innerHTML = '<div class="error">' + esc(result && result.error || "Quality scan failed") + '</div>';
      return;
    }
    activeQuality = result;
    renderQualityReport(result);
  } catch (error) {
    if (activeManagedRepo === target) $("#qualityResult").innerHTML = '<div class="error">' + esc(error.message || error) + '</div>';
  } finally {
    if (activeManagedRepo === target && $("#qualityScanBtn")) {
      $("#qualityScanBtn").disabled = false;
      $("#qualityScanBtn").textContent = t("quality_scan");
    }
  }
}
async function addManagedTags() {
  if (!activeManagedRepo) return;
  const target = activeManagedRepo;
  const text = $("#repoTagInput").value;
  const mode = $("#repoTagKind").value;
  if (!text.trim()) { toast(t("tags_placeholder")); return; }
  const button = $("#addRepoTags");
  button.disabled = true;
  $("#tagFeedback").innerHTML = '<div class="mute small">…</div>';
  try {
    const parts = (target.full_name || "").split("/");
    const result = mode === "topic"
      ? await api().add_repository_topics(target.source, text, $("#token").value.trim(), parts[0] || "", parts[1] || "")
      : await api().add_repository_tags(target.source, text, $("#token").value.trim(), parts[0] || "", parts[1] || "", target.path || "");
    if (activeManagedRepo !== target) return;
    const added = result && (mode === "topic" ? result.added : result.created) || [];
    const existing = result && result.existing || [];
    if (added.length) {
      if (mode === "topic") {
        target.topics = result.topics || Array.from(new Set((target.topics || []).concat(added)));
        if (activeManagedDetails && activeManagedDetails.repo) activeManagedDetails.repo.topics = target.topics;
        if ($("#managedTopicList")) $("#managedTopicList").innerHTML = topicMarkup(target.topics);
      } else {
        const names = repoTagNames(target);
        target.tags = Array.from(new Set(names.concat(added)));
        target.tag_count = target.tags.length;
        if (activeManagedDetails && Array.isArray(activeManagedDetails.tags)) {
          const detailNames = repoTagNames({ tags: activeManagedDetails.tags });
          const merged = Array.from(new Set(detailNames.concat(added)));
          activeManagedDetails.tags = target.source === "github" ? merged.map((name) => ({ name, sha: result.sha || "" })) : merged;
        }
        if ($("#managedTagList")) $("#managedTagList").innerHTML = tagMarkup(activeManagedDetails.tags);
      }
      renderRepoList();
      activeQuality = null;
      $("#qualityResult").innerHTML = '<div class="mute small">' + esc(t("quality_no_result")) + '</div>';
    }
    if (result && result.ok && (added.length || existing.length)) $("#repoTagInput").value = "";
    const messages = [];
    if (added.length) messages.push(t(mode === "topic" ? "topics_added" : "tags_created", { n: added.length }));
    if (existing.length) messages.push(t(mode === "topic" ? "topics_existing" : "tags_existing", { n: existing.length }));
    if (result && result.target) messages.push(t("tags_target", { target: result.target }));
    const failures = result && result.failed || [];
    if (failures.length) messages.push(t("tags_partial_error") + "\n" + failures.map((item) => item.name + ": " + item.error).join("\n"));
    if (result && result.error && !failures.length) messages.push(result.error);
    const success = Boolean(result && result.ok);
    $("#tagFeedback").innerHTML = '<div class="' + (success ? "okbox" : "error") + '">' + esc(messages.join("\n") || result && result.error || "") + '</div>';
  } catch (error) {
    if (activeManagedRepo === target) $("#tagFeedback").innerHTML = '<div class="error">' + esc(error.message || error) + '</div>';
  } finally {
    if (activeManagedRepo === target && $("#addRepoTags")) $("#addRepoTags").disabled = false;
  }
}
async function openManagedRepo(repo, runQuality) {
  if (!repo) return;
  activeManagedRepo = repo;
  activeManagedDetails = null;
  activeQuality = null;
  $("#repoDetails").innerHTML = '<div class="card mute small">Loading repository details…</div>';
  try {
    const parts = (repo.full_name || "").split("/");
    const details = repo.source === "github"
      ? await api().repository_details("github", $("#token").value.trim(), parts[0] || "", parts[1] || "", "")
      : await api().repository_details("local", "", "", "", repo.path);
    if (activeManagedRepo !== repo) return;
    renderRepoDetails(details, repo.source, repo);
    if (details.ok && repo.source === "github") {
      const info = details.repo || {};
      repo.tags = details.tags || []; repo.tag_count = repo.tags.length;
      repo.topics = info.topics || repo.topics || []; repo.private = Boolean(info.private);
      repo.archived = Boolean(info.archived); repo.description = info.description || repo.description || "";
      renderRepoList();
    }
    if (runQuality && details.ok) await runManagedQuality();
  } catch (error) {
    if (activeManagedRepo === repo) $("#repoDetails").innerHTML = '<div class="error">' + esc(error.message || error) + '</div>';
  }
}
function formatBytes(value) {
  let size = Number(value || 0);
  if (size < 1024) return size + " B";
  const units = ["KB", "MB", "GB", "TB"];
  size /= 1024;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit += 1; }
  return size.toFixed(size >= 10 ? 0 : 1) + " " + units[unit];
}
function clearMergePreview() {
  lastMergePreview = null;
  if ($("#mergeFeedback")) $("#mergeFeedback").innerHTML = "";
}
function renderMergePreview(response) {
  const output = $("#mergeFeedback");
  if (!output) return;
  if (!response || !response.ok) {
    output.innerHTML = '<div class="error">' + esc(response && response.error || t("merge_preview_error")) + '</div>';
    return;
  }
  const rows = (response.imports || []).map((item) => '<div class="preview-repo"><div><b class="ltr">' + esc(item.name) +
    '</b><small class="path ltr">' + esc(item.path) + '</small></div><span>' + esc(item.file_count) + ' ' + esc(t("merge_preview_files")) +
    '</span><span>' + esc(formatBytes(item.size_bytes)) + '</span><span>' + esc(item.commit_count) + ' ' + esc(t("merge_preview_commits")) + '</span></div>').join("");
  output.innerHTML = '<div class="preview-card"><h3>' + esc(t("merge_preview_title")) + '</h3><p class="path ltr">' + esc(response.destination) + '</p>' +
    '<div class="preview-repos">' + rows + '</div><div class="notice">' + esc(t("merge_snapshot_note")) + '</div>' +
    '<label class="chk review-check"><input id="mergeReviewed" type="checkbox"><span>' + esc(t("merge_review")) + '</span></label>' +
    '<button class="b" id="buildWorkspace" disabled>' + esc(t("merge_build")) + '</button></div>';
  $("#mergeReviewed").onchange = () => { $("#buildWorkspace").disabled = !$("#mergeReviewed").checked; };
  $("#buildWorkspace").onclick = buildMergedWorkspace;
}
async function previewLocalMerge() {
  const paths = managerRepos.filter((repo) => repo.source === "local" && selectedMergePaths.has(repo.path)).map((repo) => repo.path);
  const request = { paths, destination: $("#mergeDestination").value.trim(), name: $("#mergeName").value.trim(),
    email: $("#mergeEmail").value.trim(), skipGenerated: $("#mergeSkipGenerated").checked };
  clearMergePreview();
  if (paths.length < 2) { renderMergePreview({ ok: false, error: t("merge_need_selection") }); return; }
  if (!request.destination) { renderMergePreview({ ok: false, error: t("merge_destination_required") }); return; }
  if (!request.name || !request.email) { renderMergePreview({ ok: false, error: t("merge_identity_required") }); return; }
  const button = $("#previewMerge"); button.disabled = true; button.textContent = t("manager_loading");
  try {
    const response = await api().preview_local_merge(request.paths, request.destination, request.name, request.email, request.skipGenerated);
    if (response && response.ok) response.request = request;
    lastMergePreview = response && response.ok ? response : null;
    renderMergePreview(response);
  } catch (error) {
    renderMergePreview({ ok: false, error: error.message || String(error) });
  } finally {
    button.disabled = false; button.textContent = t("merge_preview");
  }
}
async function buildMergedWorkspace() {
  const preview = lastMergePreview;
  if (!preview || !preview.request || !$("#mergeReviewed").checked) return;
  const request = preview.request;
  const currentPaths = managerRepos.filter((repo) => repo.source === "local" && selectedMergePaths.has(repo.path)).map((repo) => repo.path);
  if (JSON.stringify(currentPaths) !== JSON.stringify(request.paths) || $("#mergeDestination").value.trim() !== request.destination ||
      $("#mergeName").value.trim() !== request.name || $("#mergeEmail").value.trim() !== request.email || $("#mergeSkipGenerated").checked !== request.skipGenerated) {
    clearMergePreview(); toast(t("merge_plan_stale")); return;
  }
  const button = $("#buildWorkspace"); button.disabled = true; button.textContent = t("manager_loading");
  try {
    const result = await api().merge_local_repositories(request.paths, request.destination, request.name,
      request.email, request.skipGenerated, true);
    if (!result || !result.ok) { lastMergePreview = null; renderMergePreview({ ok: false, error: result && result.error || t("merge_preview_error") }); return; }
    const name = (result.destination || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop();
    const localRepo = { source: "local", name: name || "combined-workspace", path: result.destination, tags: [], tag_count: 0,
      branches: 1, commit_count: result.commits_created, recommendations: [] };
    managerRepos = managerRepos.filter((repo) => repo.path !== result.destination).concat([localRepo]);
    selectedMergePaths.clear(); lastMergePreview = null;
    updateDashboardStats(); renderRepoList();
    $("#mergeFeedback").innerHTML = '<div class="okbox"><b>' + esc(t("merge_done")) + '</b><p class="path ltr">' + esc(result.destination) + '</p>' +
      '<p>' + esc(result.history_note || "") + '</p><button class="g sm" id="openMergedWorkspace">' + esc(t("merge_open")) + '</button></div>';
    $("#openMergedWorkspace").onclick = () => api().open_path(result.destination);
    toast(t("merge_done"));
  } catch (error) {
    lastMergePreview = null; renderMergePreview({ ok: false, error: error.message || String(error) });
  } finally {
    if ($("#buildWorkspace")) { $("#buildWorkspace").disabled = false; $("#buildWorkspace").textContent = t("merge_build"); }
  }
}
function cleanupChangeLabels(item) {
  const changeLabels = { archived: "cleanup_change_archived", private: "cleanup_change_private",
    has_issues: "cleanup_change_has_issues", has_wiki: "cleanup_change_has_wiki", has_projects: "cleanup_change_has_projects", delete: "cleanup_delete" };
  const changes = Object.keys(item.changes || {}).map((key) => t(changeLabels[key] || key));
  return changes.length ? changes.map((label) => '<span class="badge b-medium">' + esc(label) + '</span>').join("") :
    '<span class="badge b-ok">' + esc(t("cleanup_no_change")) + '</span>';
}
function renderCleanupPreview(plan) {
  const output = $("#cleanupPreview");
  if (!output) return;
  if (!plan || !plan.ok) {
    output.innerHTML = plan && plan.error ? '<div class="error">' + esc(plan.error) + '</div>' : "";
    return;
  }
  lastCleanupPlan = plan;
  const action = plan.action;
  const warningKey = action === "archive" ? "cleanup_warning_archive" : action === "make_private" ? "cleanup_warning_private" :
    action === "delete" ? "cleanup_warning_delete" : "cleanup_warning_features";
  const items = (plan.items || []).map((item) => '<div class="preview-repo cleanup-preview-repo"><div><b class="ltr">' + esc(item.full_name) +
    '</b><small>' + esc(item.description || "") + '</small></div><span>' + esc(item.private ? t("manager_private") : t("manager_public")) + '</span>' +
    '<span>★ ' + esc(item.stars || 0) + ' · ⑂ ' + esc(item.forks || 0) + ' · ' + esc(item.open_issues || 0) + ' ' + esc(t("cleanup_open_items")) + '</span><div>' + cleanupChangeLabels(item) + '</div></div>').join("");
  const typed = action === "delete" ? '<label class="f" for="cleanupTypedConfirm">' + esc(t("cleanup_type_delete")) + '</label>' +
    '<code class="confirmation-phrase ltr">' + esc(plan.items[0].confirmation_phrase) + '</code><input id="cleanupTypedConfirm" type="text" dir="ltr" autocomplete="off">' : "";
  output.innerHTML = '<div class="preview-card cleanup-plan"><h3>' + esc(t("cleanup_plan_title")) + '</h3><div class="cleanup-preview-list">' + items + '</div>' +
    '<div class="notice ' + (action === "delete" ? "danger-notice" : "") + '">' + esc(t(warningKey)) + '</div>' + typed +
    '<label class="chk review-check"><input id="cleanupReviewed" type="checkbox"><span>' + esc(t("cleanup_review")) + '</span></label>' +
    '<button class="b ' + (action === "delete" ? "danger" : "") + '" id="applyCleanup" disabled>' + esc(t("cleanup_apply")) + '</button></div>';
  const updateButton = () => {
    const reviewed = $("#cleanupReviewed").checked;
    const phraseOk = action !== "delete" || $("#cleanupTypedConfirm").value.trim() === plan.items[0].confirmation_phrase;
    $("#applyCleanup").disabled = !(reviewed && phraseOk);
  };
  $("#cleanupReviewed").onchange = updateButton;
  if ($("#cleanupTypedConfirm")) $("#cleanupTypedConfirm").oninput = updateButton;
  $("#applyCleanup").onclick = applyCleanupPlan;
}
async function previewCleanupPlan() {
  const names = managerRepos.filter((repo) => repo.source === "github" && selectedCleanupNames.has(repo.full_name)).map((repo) => repo.full_name);
  const action = $("#cleanupAction").value;
  lastCleanupPlan = null; $("#cleanupPreview").innerHTML = "";
  if (!names.length) { renderCleanupPreview({ ok: false, error: t("cleanup_selection_error") }); return; }
  if (action === "delete" && names.length !== 1) { renderCleanupPreview({ ok: false, error: t("cleanup_delete_requires_one") }); return; }
  const button = $("#previewCleanup"); button.disabled = true; button.textContent = t("manager_loading");
  try {
    const plan = await api().preview_repository_cleanup(names, action, $("#token").value.trim());
    renderCleanupPreview(plan);
  } catch (error) {
    renderCleanupPreview({ ok: false, error: error.message || String(error) });
  } finally {
    button.disabled = false; button.textContent = t("cleanup_preview");
  }
}
async function applyCleanupPlan() {
  const plan = lastCleanupPlan;
  if (!plan || !$("#cleanupReviewed").checked) return;
  const names = plan.items.map((item) => item.full_name);
  const confirmation = $("#cleanupTypedConfirm") ? $("#cleanupTypedConfirm").value.trim() : "";
  const button = $("#applyCleanup"); button.disabled = true; button.textContent = t("manager_loading");
  try {
    const result = await api().apply_repository_cleanup(names, plan.action, true, confirmation, $("#token").value.trim());
    if (!result || !result.ok) { lastCleanupPlan = null; renderCleanupPreview({ ok: false, error: result && result.error || t("cleanup_result_failed") }); return; }
    const rows = (result.results || []).map((item) => '<div class="' + (item.ok ? "cleanup-result-ok" : "cleanup-result-error") + '">' +
      (item.ok ? "✓ " : "! ") + '<b class="ltr">' + esc(item.full_name) + '</b> — ' + esc(item.ok ?
        (item.unchanged ? t("cleanup_no_change") : t("cleanup_done_item")) : item.error || t("cleanup_result_failed")) + '</div>').join("");
    lastCleanupPlan = null; selectedCleanupNames.clear();
    $("#cleanupPreview").innerHTML = '<div class="' + (result.failure_count ? "error" : "okbox") + '"><b>' +
      esc(result.failure_count ? t("cleanup_result_failed") : t("cleanup_result_ok")) + '</b>' + rows + '</div>';
    await loadRepositories();
  } catch (error) {
    lastCleanupPlan = null; renderCleanupPreview({ ok: false, error: error.message || String(error) });
  } finally {
    if ($("#applyCleanup")) { $("#applyCleanup").disabled = false; $("#applyCleanup").textContent = t("cleanup_apply"); }
  }
}
function invalidateCleanupPreview() {
  lastCleanupPlan = null;
  if ($("#cleanupPreview")) $("#cleanupPreview").innerHTML = "";
}

$("#repoSearch").addEventListener("input", renderRepoList);
$("#repoSourceFilter").addEventListener("change", renderRepoList);
$("#repoSort").addEventListener("change", renderRepoList);
$("#previewMerge").onclick = previewLocalMerge;
$("#mergeDestination").addEventListener("input", clearMergePreview);
$("#mergeSkipGenerated").addEventListener("change", clearMergePreview);
$("#mergeName").addEventListener("input", clearMergePreview);
$("#mergeEmail").addEventListener("input", clearMergePreview);
$("#browseMergeDestination").onclick = async () => {
  const path = await api().browse(); if (path) { $("#mergeDestination").value = path; clearMergePreview(); }
};
$("#cleanupAction").addEventListener("change", invalidateCleanupPreview);
$("#previewCleanup").onclick = previewCleanupPlan;

$("#browseLocalRepo").onclick = async () => {
  const path = await api().browse();
  if (path) $("#localRepoPath").value = path;
};
async function loadRepositories() {
  const button = $("#loadRepos");
  if (!button) return;
  button.disabled = true;
  $("#managerError").classList.add("hide");
  try {
    const path = $("#localRepoPath").value.trim();
    const result = await api().list_repositories($("#token").value.trim(), path ? [path] : []);
    if (!result || !result.ok) {
      $("#managerError").textContent = result && result.error || "Could not load repositories.";
      $("#managerError").classList.remove("hide");
      return;
    }
    state.githubLogin = result.login || state.githubLogin;
    managerRepos = [...(result.github || []), ...(result.local || [])];
    selectedMergePaths = new Set(Array.from(selectedMergePaths).filter((value) => managerRepos.some((repo) => repo.source === "local" && repo.path === value)));
    selectedCleanupNames = new Set(Array.from(selectedCleanupNames).filter((value) => managerRepos.some((repo) => repo.source === "github" && repo.full_name === value)));
    updateDashboardStats(); renderRepoList();
    if (result.errors && result.errors.length) toast(result.errors.map((item) => item.path + ": " + item.error).join("\n"));
    $("#workspaceGreeting").textContent = "@" + (result.login || "GitHub");
  } catch (error) {
    $("#managerError").textContent = error.message || String(error);
    $("#managerError").classList.remove("hide");
  } finally {
    button.disabled = false;
    button.textContent = t("manager_refresh");
  }
}
$("#loadRepos").onclick = loadRepositories;

/* End developer signature: Yusuf Al-Hamzi (email not supplied) */
