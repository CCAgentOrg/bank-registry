/* review.js — Review → PR for the bank.in active-bank master. Static, no deps. */
const REPO = "CCAgentOrg/bank-registry";
const LS_KEY = "bankin-review-decisions-v1";
const TOKEN_KEY = "bankin-review-token";
const PAGE_SIZE = 30;

const KIND_LABELS = {
  apex_review: "Apex — name candidates",
  apex_unmatched: "Apex — no registrant",
  rbi_bank_unmatched: "RBI bank — no IFSC binding",
  ifsc_orphan: "IFSC orphan — commercial legacy",
};
const CATEGORIES = ["ucb-o", "ucb-s", "dccb", "scb", "lab", "psb", "private", "foreign", "sfb", "pb", "rrb", "other"];

const state = {
  queue: [],
  counts: {},
  index: [],
  decisions: {},
  kind: "",
  q: "",
  page: 1,
  showDecided: false,
};

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const slugify = (s) => String(s).normalize("NFKD").replace(/[^\x00-\x7F]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "bank";

function saveDecisions() {
  try { localStorage.setItem(LS_KEY, JSON.stringify(state.decisions)); } catch {}
}
function itemKey(it) {
  if (it.kind === "apex_review" || it.kind === "apex_unmatched") return "apex:" + it.apex;
  if (it.kind === "rbi_bank_unmatched") return "rbi:" + it.id;
  if (it.kind === "ifsc_orphan") return "ifsc:" + it.codes.join(",");
  return "x:" + JSON.stringify(it).slice(0, 40);
}
function decisionFor(it) { return state.decisions[itemKey(it)]; }

function decSummary(dec) {
  if (dec.t === "assign") return `apex ${dec.apex} → ${dec.code}${dec.name ? " (" + dec.name + ")" : ""}`;
  if (dec.t === "ignore") return `ignore apex ${dec.apex}`;
  if (dec.t === "new") return `new bank "${dec.name}" [${dec.category}] ← ${dec.apex} (id ${dec.id})`;
  if (dec.t === "bind") return `bind code ${dec.codes.join(",")} → ${dec.name || dec.id}`;
  if (dec.t === "flag") return `flag ${dec.codes.join(",")} = ${dec.flag}`;
  return JSON.stringify(dec);
}

/* ---------- data ---------- */
function searchBanks(q, limit = 8) {
  q = q.trim().toLowerCase();
  if (!q) return [];
  const scored = [];
  for (const b of state.index) {
    const n = (b.name || "").toLowerCase();
    const c = (b.i || []).join(",").toLowerCase();
    let s = 0;
    if (c === q) s = 100;
    else if (c.startsWith(q)) s = 80;
    else if (n.startsWith(q)) s = 60;
    else if (n.includes(q)) s = 30;
    else if (c.includes(q)) s = 20;
    else if ((b.id || "").includes(q)) s = 10;
    if (s) scored.push([s, b]);
  }
  scored.sort((a, b) => b[0] - a[0] || a[1].name.localeCompare(b[1].name));
  return scored.slice(0, limit).map((x) => x[1]);
}

/* ---------- rendering ---------- */
function renderKindOptions() {
  const sel = $("#rv-kind");
  const kinds = ["apex_review", "apex_unmatched", "rbi_bank_unmatched", "ifsc_orphan"];
  sel.innerHTML = `<option value="">All queue items (${state.queue.length})</option>` +
    kinds.map((k) => `<option value="${k}">${esc(KIND_LABELS[k] || k)} (${state.counts[k] || 0})</option>`).join("");
}

function filteredItems() {
  const q = state.q.trim().toLowerCase();
  return state.queue.filter((it) => {
    if (state.kind && it.kind !== state.kind) return false;
    if (!state.showDecided && decisionFor(it)) return false;
    if (q) {
      const hay = [
        it.apex, it.regr, it.name, it.id, it.reason,
        (it.codes || []).join(" "),
        ...(it.candidates || []).map((c) => [c.code, c.name, c.id].join(" ")),
      ].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function candidateButtons(cands, attrs) {
  return (cands || []).map((c) => {
    const score = typeof c.score === "number" ? c.score : c.similarity;
    const code = c.code || c.codes && c.codes[0] || "";
    const name = c.name || "";
    const extra = attrs(c, code);
    return `<button ${extra} data-code="${esc(code)}" data-name="${esc(name)}">${esc(code || c.id || "")} · ${esc(name)} <small>${score != null ? Number(score).toFixed(2) : ""}</small></button>`;
  }).join("");
}

function renderApexItem(it) {
  const key = itemKey(it);
  const cands = candidateButtons(it.candidates, (c) => `data-act="assign" data-apex="${esc(it.apex)}"`);
  return `<div class="rv-item" data-key="${esc(key)}">
    <div class="rv-head">
      <span class="rv-kind">${esc(KIND_LABELS[it.kind] || it.kind)}</span>
      <span class="rv-apex">${esc(it.apex)}</span>
      ${it.regr ? `<span class="rv-regr">${esc(it.regr)}</span>` : (it.reason ? `<span class="rv-regr">${esc(it.reason)}</span>` : "")}
    </div>
    ${cands ? `<div class="rv-cands">${cands}</div>` : ""}
    <div class="rv-actions">
      <input type="search" class="rv-bankq" data-apex="${esc(it.apex)}" placeholder="…or search an active bank by name / IFSC code">
      <button class="ghost" data-act="ignore" data-apex="${esc(it.apex)}">Ignore apex</button>
      <button class="ghost" data-act="newbank" data-apex="${esc(it.apex)}" data-name="${esc(it.regr || "")}">New bank…</button>
    </div>
    <div class="rv-res" data-res="${esc(it.apex)}"></div>
  </div>`;
}

function renderRbiItem(it) {
  const key = itemKey(it);
  const cands = candidateButtons(it.candidates, (c) => `data-act="bind-rbi" data-id="${esc(it.id)}"`);
  return `<div class="rv-item" data-key="${esc(key)}">
    <div class="rv-head">
      <span class="rv-kind">${esc(KIND_LABELS[it.kind])}</span>
      <span class="rv-apex">${esc(it.name)}</span>
      <span class="rv-regr">${esc(it.category)}${it.apex ? " · " + esc(it.apex) : ""}</span>
    </div>
    ${cands ? `<div class="rv-cands">${cands}</div>` : ""}
    <div class="rv-actions">
      <input type="text" class="rv-codeq" data-id="${esc(it.id)}" maxlength="4" placeholder="4-letter IFSC code (e.g. AUBL)">
      <button class="ghost" data-act="bind-code" data-id="${esc(it.id)}">Bind code</button>
    </div>
  </div>`;
}

function renderOrphanItem(it) {
  const key = itemKey(it);
  const codes = (it.codes || []).join(",");
  const cands = (it.candidates || []).map((c) =>
    `<button data-act="bind-orphan" data-id="${esc(c.id)}" data-codes="${esc(codes)}" data-name="${esc(c.name)}">${esc(c.name)} <small>${Number(c.similarity).toFixed(2)}</small></button>`
  ).join("");
  return `<div class="rv-item" data-key="${esc(key)}">
    <div class="rv-head">
      <span class="rv-kind">${esc(KIND_LABELS[it.kind])}</span>
      <span class="rv-apex">${esc(it.name)}</span>
      <code>${esc(codes)}</code>
      <span class="rv-regr">${esc(it.category)} · ${it.branches} branch${it.branches === 1 ? "" : "es"}</span>
    </div>
    ${cands ? `<div class="rv-cands">bind to RBI bank: ${cands}</div>` : ""}
    <div class="rv-actions">
      <button class="ghost" data-act="flag" data-codes="${esc(codes)}" data-flag="legacy">Legacy / merged</button>
      <button class="ghost" data-act="flag" data-codes="${esc(codes)}" data-flag="nonbank">Non-bank</button>
      <button class="ghost" data-act="flag" data-codes="${esc(codes)}" data-flag="active">Active (IFSC-only)</button>
    </div>
  </div>`;
}

function renderItem(it) {
  const dec = decisionFor(it);
  if (dec) {
    return `<div class="rv-item" style="opacity:.8;border-style:dashed">
      <div class="rv-head">
        <span class="rv-kind">decided</span>
        <span class="rv-apex">${esc(it.apex || it.name || "")}</span>
        <span class="rv-regr">${esc(decSummary(dec))}</span>
        <button class="ghost" data-act="undo" data-key="${esc(itemKey(it))}">Undo</button>
      </div>
    </div>`;
  }
  if (it.kind === "apex_review" || it.kind === "apex_unmatched") return renderApexItem(it);
  if (it.kind === "rbi_bank_unmatched") return renderRbiItem(it);
  if (it.kind === "ifsc_orphan") return renderOrphanItem(it);
  return "";
}

function render() {
  const items = filteredItems();
  const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  if (state.page > pages) state.page = pages;
  const slice = items.slice((state.page - 1) * PAGE_SIZE, state.page * PAGE_SIZE);
  $("#rv-list").innerHTML = slice.map(renderItem).join("") ||
    `<div class="rv-empty">Nothing here. Pick another filter, or <label style="text-decoration:underline"><input type="checkbox" id="rv-showdecided2"> show decided items</label>.</div>`;
  const sd2 = document.querySelector("#rv-showdecided2");
  if (sd2) sd2.checked = state.showDecided;
  if (sd2) sd2.addEventListener("change", (e) => { state.showDecided = e.target.checked; $("#rv-showdecided").checked = e.target.checked; state.page = 1; render(); });
  $("#rv-meta").textContent = `${items.length} item${items.length === 1 ? "" : "s"}${state.kind ? " · " + KIND_LABELS[state.kind] : ""}`;
  $("#rv-pager").innerHTML = pages > 1
    ? `<button data-act="prevpage" ${state.page === 1 ? "disabled" : ""}>← Prev</button>
       <span class="pinfo">page ${state.page} / ${pages}</span>
       <button data-act="nextpage" ${state.page === pages ? "disabled" : ""}>Next →</button>`
    : "";
  renderDecisions();
  $("#qcount").textContent = `${state.queue.length} open items · ${Object.keys(state.decisions).length} decided in this browser`;
}

function renderDecisions() {
  const entries = Object.entries(state.decisions);
  $("#rv-n").textContent = entries.length;
  $("#rv-decisions").innerHTML = entries.length
    ? entries.map(([k, v]) => `<div class="rv-decision"><span>${esc(decSummary(v))}</span><button data-act="undo" data-key="${esc(k)}" title="undo">×</button></div>`).join("")
    : `<div class="rv-regr">No decisions yet. Pick a candidate, search a bank, or flag a code.</div>`;
  updateIssueLink();
}

function updateIssueLink() {
  const a = $("#rv-issue");
  const n = Object.keys(state.decisions).length;
  if (!n) { a.textContent = "Open a GitHub issue with these decisions"; a.removeAttribute("href"); return; }
  const date = new Date().toISOString().slice(0, 10);
  const json = JSON.stringify(buildDelta(), null, 1);
  let body = `Review decisions exported from review.html (${date}) — ${n} decision(s).\n\nApply by editing master/overrides.json (merge, then rebuild with scripts/build_master.py).\n\n\`\`\`json\n${json}\n\`\`\`\n`;
  const title = `review: ${n} decision(s) (${date})`;
  let url = `https://github.com/${REPO}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}`;
  if (url.length > 7500) {
    body = `Review decisions exported from review.html (${date}) — ${n} decision(s).\n\nThe decision JSON is too large for an issue URL — attach or paste the decisions.json exported from the page.\n\n${Object.values(state.decisions).map((v) => "- " + decSummary(v)).join("\n")}`;
    url = `https://github.com/${REPO}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}`;
  }
  a.href = url;
  a.textContent = `Open a GitHub issue with these decisions (${n})`;
}

/* ---------- decisions → override delta ---------- */
function buildDelta() {
  const d = { apex_assignments: {}, apex_flags: {}, bank_ifsc: {}, ifsc_flags: {}, new_banks: [] };
  for (const v of Object.values(state.decisions)) {
    if (v.t === "assign") d.apex_assignments[v.apex] = v.code;
    else if (v.t === "ignore") d.apex_flags[v.apex] = "ignored";
    else if (v.t === "new") d.new_banks.push({ id: v.id, name: v.name, category: v.category, apexes: [v.apex], ifsc_codes: [] });
    else if (v.t === "bind") d.bank_ifsc[v.id] = Array.from(new Set([...(d.bank_ifsc[v.id] || []), ...(v.codes || [])]));
    else if (v.t === "flag") for (const c of v.codes) d.ifsc_flags[c] = v.flag;
  }
  return d;
}

function mergeOverrides(cur, delta) {
  cur.apex_assignments = Object.assign(cur.apex_assignments || {}, delta.apex_assignments);
  cur.apex_flags = Object.assign(cur.apex_flags || {}, delta.apex_flags);
  cur.ifsc_flags = Object.assign(cur.ifsc_flags || {}, delta.ifsc_flags);
  cur.bank_ifsc = cur.bank_ifsc || {};
  for (const [id, codes] of Object.entries(delta.bank_ifsc)) {
    const old = cur.bank_ifsc[id];
    const oldArr = Array.isArray(old) ? old : (old ? [old] : []);
    cur.bank_ifsc[id] = Array.from(new Set([...oldArr, ...codes]));
  }
  if (delta.new_banks.length) cur.new_banks = cur.new_banks || [];
  for (const nb of delta.new_banks) {
    const ex = cur.new_banks.find((x) => x.id === nb.id);
    if (ex) ex.apexes = Array.from(new Set([...(ex.apexes || []), ...nb.apexes]));
    else cur.new_banks.push(nb);
  }
  return cur;
}

/* ---------- GitHub PR ---------- */
function b64enc(str) {
  const bytes = new TextEncoder().encode(str);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}
function b64dec(b64) {
  const bin = atob(String(b64).replace(/\n/g, ""));
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}
async function gh(method, path, token, body) {
  const res = await fetch("https://api.github.com" + path, {
    method,
    headers: {
      Authorization: "Bearer " + token,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  let j = {};
  try { j = await res.json(); } catch {}
  if (!res.ok) throw new Error(`${res.status} ${j.message || res.statusText}`);
  return j;
}
function setStatus(msg, cls) {
  const el = $("#rv-status");
  el.className = "rv-status" + (cls ? " " + cls : "");
  el.textContent = msg;
}

async function raisePr() {
  const token = $("#rv-token").value.trim();
  const entries = Object.values(state.decisions);
  if (!token) return setStatus("Paste a fine-grained GitHub token first (Contents + Pull requests, read & write on " + REPO + ").", "err");
  if (!entries.length) return setStatus("No decisions to submit.", "err");
  if ($("#rv-remember").checked) { try { sessionStorage.setItem(TOKEN_KEY, token); } catch {} }
  const btn = $("#rv-pr");
  btn.disabled = true;
  try {
    setStatus("reading main…");
    const ref = await gh("GET", `/repos/${REPO}/git/ref/heads/main`, token);
    const headSha = ref.object.sha;
    const date = new Date().toISOString().slice(0, 10);
    const branch = `review/${date}-${Math.random().toString(36).slice(2, 6)}`;
    setStatus("creating branch " + branch + "…");
    await gh("POST", `/repos/${REPO}/git/refs`, token, { ref: `refs/heads/${branch}`, sha: headSha });
    setStatus("reading master/overrides.json…");
    const file = await gh("GET", `/repos/${REPO}/contents/master/overrides.json?ref=main`, token);
    let cur = {};
    try { cur = JSON.parse(b64dec(file.content)); } catch { cur = { schema: 1 }; }
    mergeOverrides(cur, buildDelta());
    if (!cur.schema) cur.schema = 1;
    setStatus("writing master/overrides.json…");
    const content = b64enc(JSON.stringify(cur, null, 2) + "\n");
    await gh("PUT", `/repos/${REPO}/contents/master/overrides.json`, token, {
      message: `review: ${entries.length} decision(s) from review.html`,
      content, sha: file.sha, branch,
    });
    setStatus("opening PR…");
    const body = `Decisions exported from the Review → PR page (${entries.length}).\n\n` +
      entries.map((v) => "- " + decSummary(v)).join("\n") +
      `\n\nMerging updates \`master/overrides.json\`; the daily rebuild applies them with \`scripts/build_master.py\`.`;
    const pr = await gh("POST", `/repos/${REPO}/pulls`, token, {
      title: `review: ${entries.length} decision(s) (${date})`,
      head: branch,
      base: "main",
      body,
    });
    const el = $("#rv-status");
    el.className = "rv-status ok";
    el.innerHTML = `PR opened: <a href="${esc(pr.html_url)}" target="_blank" rel="noopener">#${pr.number}</a>`;
  } catch (err) {
    setStatus("PR failed: " + err.message, "err");
  } finally {
    btn.disabled = false;
  }
}

/* ---------- event wiring ---------- */
function applyApexAssign(apex, code, name) {
  if (!code) { alert("That bank has no IFSC code yet — bind an IFSC code first (RBI-bank queue) or pick another bank."); return; }
  state.decisions["apex:" + apex] = { t: "assign", apex, code, name };
  saveDecisions(); render();
}

function handleClick(e) {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const act = btn.dataset.act;
  if (act === "assign") {
    applyApexAssign(btn.dataset.apex, btn.dataset.code, btn.dataset.name);
  } else if (act === "ignore") {
    state.decisions["apex:" + btn.dataset.apex] = { t: "ignore", apex: btn.dataset.apex };
    saveDecisions(); render();
  } else if (act === "newbank") {
    const apex = btn.dataset.apex;
    const def = (btn.dataset.name || apex.replace(/\.bank\.in$/, "")).toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
    const name = prompt("Bank name (canonical):", def);
    if (!name) return;
    const category = prompt("Category: " + CATEGORIES.join(" | "), "ucb-o");
    if (!category) return;
    if (!CATEGORIES.includes(category)) { alert("Unknown category: " + category); return; }
    let id = slugify(name);
    while (state.index.some((b) => b.id === id)) id += "-2";
    state.decisions["apex:" + apex] = { t: "new", apex, id, name: name.trim(), category };
    saveDecisions(); render();
  } else if (act === "bind-rbi") {
    const id = btn.dataset.id;
    state.decisions["rbi:" + id] = { t: "bind", id, codes: [btn.dataset.code], name: btn.dataset.name };
    saveDecisions(); render();
  } else if (act === "bind-code") {
    const input = btn.parentElement.querySelector(".rv-codeq");
    const code = (input.value || "").trim().toUpperCase();
    if (!/^[A-Z0-9]{4}$/.test(code)) { alert("Enter a 4-character IFSC bank code (letters)."); return; }
    const id = btn.dataset.id;
    state.decisions["rbi:" + id] = { t: "bind", id, codes: [code] };
    saveDecisions(); render();
  } else if (act === "bind-orphan") {
    const codes = (btn.dataset.codes || "").split(",").filter(Boolean);
    const id = btn.dataset.id;
    state.decisions["ifsc:" + codes.join(",")] = { t: "bind", id, codes, name: btn.dataset.name };
    saveDecisions(); render();
  } else if (act === "flag") {
    const codes = (btn.dataset.codes || "").split(",").filter(Boolean);
    state.decisions["ifsc:" + codes.join(",")] = { t: "flag", codes, flag: btn.dataset.flag };
    saveDecisions(); render();
  } else if (act === "undo") {
    delete state.decisions[btn.dataset.key];
    saveDecisions(); render();
  } else if (act === "prevpage") {
    state.page = Math.max(1, state.page - 1); render();
  } else if (act === "nextpage") {
    state.page += 1; render();
  }
}

function handleInput(e) {
  const t = e.target;
  if (t.classList && t.classList.contains("rv-bankq")) {
    const apex = t.dataset.apex;
    const box = document.querySelector(`.rv-res[data-res="${CSS.escape(apex)}"]`);
    if (!box) return;
    const matches = searchBanks(t.value, 8);
    box.innerHTML = matches.map((b) => {
      const code = (b.i || [])[0] || "";
      return `<button data-act="assign" data-apex="${esc(apex)}" data-code="${esc(code)}" data-name="${esc(b.name)}">${esc(b.name)} <small>${esc((b.i || []).join(",") || "no IFSC code")}</small></button>`;
    }).join("") || (t.value.trim() ? `<span class="rv-regr">no active bank matches</span>` : "");
  }
}

function wire() {
  document.addEventListener("click", handleClick);
  document.addEventListener("input", handleInput);
  $("#rv-kind").addEventListener("change", (e) => { state.kind = e.target.value; state.page = 1; render(); });
  $("#rv-search").addEventListener("input", (e) => { state.q = e.target.value; state.page = 1; render(); });
  $("#rv-showdecided").addEventListener("change", (e) => { state.showDecided = e.target.checked; state.page = 1; render(); });
  $("#rv-pr").addEventListener("click", raisePr);
  $("#rv-download").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(buildDelta(), null, 2) + "\n"], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `review-decisions-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  });
}

async function init() {
  try {
    const [q, idx] = await Promise.all([
      fetch("master/review-queue.json").then((r) => r.json()),
      fetch("master/banks-index.json").then((r) => r.json()),
    ]);
    state.queue = q.items || [];
    state.counts = q.counts || {};
    state.index = idx || [];
  } catch (err) {
    $("#rv-list").innerHTML = `<div class="rv-empty">Could not load master/review-queue.json — ${esc(err.message)}</div>`;
    return;
  }
  try { state.decisions = JSON.parse(localStorage.getItem(LS_KEY) || "{}") || {}; } catch { state.decisions = {}; }
  try {
    const tok = sessionStorage.getItem(TOKEN_KEY);
    if (tok) { $("#rv-token").value = tok; $("#rv-remember").checked = true; }
  } catch {}
  renderKindOptions();
  wire();
  render();
}

init();
