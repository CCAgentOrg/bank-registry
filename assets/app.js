/* bank.in Birth & Death Registry — static, no deps */
const state = {
  stats: null, banks: [], hosts: [], byBank: new Map(),
  tab: "census",
  view: "banks",
  q: "",
  status: "all",
  sort: "hosts-desc",
  page: 1,
  pageSize: 50,
  expanded: null,
  master: null,
  masterLoading: false,
  mQ: "", mCat: "all", mSort: "branches-desc", mPage: 1, mExpanded: null,
};

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => Number(n).toLocaleString("en-IN");
const STATUS_LABEL = { a: "alive", s: "silent", d: "dead" };

async function init() {
  const [stats, banks, hosts, reports] = await Promise.all([
    fetch("data/stats.json").then((r) => r.json()),
    fetch("data/banks.json").then((r) => r.json()),
    fetch("data/hosts.json").then((r) => r.json()),
    fetch("data/reports.json").then((r) => r.json()),
  ]);
  state.stats = stats;
  state.banks = banks;
  state.hosts = hosts;
  state.reports = reports;
  for (const h of hosts) {
    if (!state.byBank.has(h.a)) state.byBank.set(h.a, []);
    state.byBank.get(h.a).push(h);
  }
  renderHero();
  syncControls();
  renderCensus();
  renderTimeline();
  renderDeaths();
  renderTrivia();
  renderReports();
  renderAbout();
  wire();
  const params = new URLSearchParams(location.search);
  const q = params.get("q");
  if (q) {
    state.q = q.trim();
    const el = $("#search");
    if (el) el.value = q;
    renderCensus();
  }
  const tab = params.get("tab");
  if (tab && document.getElementById(`panel-${tab}`)) switchTab(tab);
}

/* ---------- Hero & stat strip ---------- */
function renderHero() {
  const t = state.stats.totals;
  $("#snapshot").textContent = state.stats.snapshot;
  const htEl = $("#hero-totals");
  if (htEl) htEl.textContent = `${fmt(t.hosts)} hosts across ${fmt(t.banks)} banks`;
  document.querySelectorAll(".js-snapshot").forEach((el) => (el.textContent = state.stats.snapshot));
  const strip = $("#stats-strip");
  const defs = [
    ["banks", fmt(t.banks), "banks", "", "census", "all"],
    ["hosts", fmt(t.hosts), "hosts", "", "census", "hosts"],
    ["alive", fmt(t.alive), "alive", "a", "census", "alive"],
    ["silent", fmt(t.silent), "silent", "s", "census", "silent"],
    ["dead", fmt(t.dead), "verified dead", "d", "census", "dead"],
    ["signed", fmt(t.banks_signed), "banks signed", "", "census", "signed"],
  ];
  strip.innerHTML = defs.map(([cls, num, lbl, dotcls, tab, target]) => `
    <button class="stat ${cls}" data-goto="${tab}" data-target="${target}">
      <span class="num">${num}</span>
      <span class="lbl">${dotcls ? `<i class="dot" style="background:var(--${dotcls === "a" ? "green" : dotcls === "s" ? "amber" : "red"})"></i>` : ""}${lbl}</span>
    </button>`).join("");
  strip.querySelectorAll(".stat").forEach((b) => b.addEventListener("click", () => {
    const target = b.dataset.target;
    if (target === "hosts") { switchTab("census"); setView("hosts"); return; }
    switchTab("census"); setView("banks");
    if (target === "signed") { state.status = "signed"; state.q = ""; }
    else if (target === "alive" || target === "silent" || target === "dead") { state.status = target; state.q = ""; }
    else { state.status = "all"; state.q = ""; }
    state.page = 1;
    syncControls();
    renderCensus();
  }));
}

/* ---------- Tabs ---------- */
function switchTab(name) {
  state.tab = name;
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll(".tab-panel").forEach((p) => { p.hidden = p.id !== `panel-${name}`; });
  if (name === "master") loadMaster();
}

/* ---------- Census controls ---------- */
function setView(v) {
  state.view = v; state.page = 1;
  if (v === "hosts" && state.pageSize === 50) state.pageSize = 100;
  syncControls();
  renderCensus();
}

function syncControls() {
  document.querySelectorAll("#view-seg button").forEach((b) => b.classList.toggle("on", b.dataset.view === state.view));
  $("#search").value = state.q;
  $("#search").placeholder = state.view === "banks"
    ? `Search ${fmt(state.stats.totals.banks)} banks — domain, registrant, IFSC code…`
    : `Search ${fmt(state.stats.totals.hosts)} hosts — domain, page title…`;
  const sel = $("#sort");
  sel.innerHTML = state.view === "banks"
    ? `<option value="hosts-desc">Most hosts</option>
       <option value="name-asc">Name A→Z</option>
       <option value="created-desc">Newest born</option>
       <option value="created-asc">Oldest born</option>
       <option value="first-desc">Newest in census</option>
       <option value="first-asc">Earliest in census</option>`
    : `<option value="name-asc">Name A→Z</option>
       <option value="first-desc">Newest discovery</option>
       <option value="first-asc">Earliest discovery</option>
       <option value="status">Status</option>`;
  sel.value = state.sort;
  renderStatusChips();
}

function renderStatusChips() {
  const box = $("#status-chips");
  if (state.view === "banks") {
    const b = state.banks;
    const chips = [
      ["all", "All", b.length],
      ["alive", "Alive", b.filter((x) => x.a > 0).length],
      ["silent", "Silent", b.filter((x) => x.a === 0 && x.dl === 0 && x.h > 0).length],
      ["dead", "Has dead", b.filter((x) => x.dl > 0).length],
      ["signed", "DNSSEC signed", b.filter((x) => x.sig).length],
    ];
    box.innerHTML = chips.map(([k, lbl, n]) =>
      `<button class="chip ${state.status === k ? "on" : ""}" data-status="${k}">${lbl} <span class="n">${fmt(n)}</span></button>`).join("");
  } else {
    const h = state.hosts;
    const c = { all: h.length, alive: 0, silent: 0, dead: 0 };
    for (const x of h) c[STATUS_LABEL[x.s]]++;
    const chips = [["all", "All", c.all], ["alive", "Alive", c.alive], ["silent", "Silent", c.silent], ["dead", "Dead", c.dead]];
    box.innerHTML = chips.map(([k, lbl, n]) =>
      `<button class="chip ${state.status === k ? "on" : ""}" data-status="${k}">${lbl} <span class="n">${fmt(n)}</span></button>`).join("");
  }
  box.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => {
    state.status = c.dataset.status; state.page = 1; renderStatusChips(); renderCensus();
  }));
}

/* ---------- Census tables ---------- */
function matches(q, fields) {
  if (!q) return true;
  const toks = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = fields.join(" ").toLowerCase();
  return toks.every((t) => hay.includes(t));
}

function filterBanks() {
  const q = state.q;
  let rows = state.banks.filter((b) => {
    if (state.status === "alive" && !(b.a > 0)) return false;
    if (state.status === "silent" && !(b.a === 0 && b.dl === 0 && b.h > 0)) return false;
    if (state.status === "dead" && !(b.dl > 0)) return false;
    if (state.status === "signed" && !b.sig) return false;
    if (q) {
      const hostsOf = (state.byBank.get(b.d) || []).map((h) => h.d).join(" ");
      const qq = q.trim().toLowerCase().replace(/^([a-z]{4})0[a-z0-9]+$/, "$1");
      if (!matches(qq, [b.d, b.regr, hostsOf, b.ic || "", b.ifn || ""])) return false;
    }
    return true;
  });
  const cmp = {
    "hosts-desc": (x, y) => y.h - x.h || x.d.localeCompare(y.d),
    "name-asc": (x, y) => x.d.localeCompare(y.d),
    "created-desc": (x, y) => (y.created || "").localeCompare(x.created || ""),
    "created-asc": (x, y) => (x.created || "9999").localeCompare(y.created || "9999"),
    "first-desc": (x, y) => (y.ourfirst || "").localeCompare(x.ourfirst || ""),
    "first-asc": (x, y) => (x.ourfirst || "9999").localeCompare(y.ourfirst || "9999"),
  }[state.sort];
  rows.sort(cmp);
  return rows;
}

function filterHosts() {
  let rows = state.hosts.filter((h) => {
    if (state.status !== "all" && STATUS_LABEL[h.s] !== state.status) return false;
    if (state.q && !matches(state.q, [h.d, h.t, h.a])) return false;
    return true;
  });
  const order = { a: 0, s: 1, d: 2 };
  const cmp = {
    "name-asc": (x, y) => x.d.localeCompare(y.d),
    "first-desc": (x, y) => (y.f || "").localeCompare(x.f || ""),
    "first-asc": (x, y) => (x.f || "9999").localeCompare(y.f || "9999"),
    "status": (x, y) => order[x.s] - order[y.s] || x.d.localeCompare(y.d),
  }[state.sort];
  rows.sort(cmp);
  return rows;
}

function statusBadge(s) {
  const lbl = { a: "alive", s: "silent", d: "dead" }[s];
  return `<span class="badge ${lbl}"><span class="dot"></span>${lbl}</span>`;
}

function lifeBar(b) {
  const tot = b.h || 1;
  const pa = (b.a / tot) * 100, ps = (b.s / tot) * 100, pd = (b.dl / tot) * 100;
  return `<div class="lifebar" title="${b.a} alive · ${b.s} silent · ${b.dl} dead"><i class="a" style="width:${pa}%"></i><i class="s" style="width:${ps}%"></i><i class="d" style="width:${pd}%"></i></div>
          <div class="life-nums">${b.a}/${b.s}/${b.dl}</div>`;
}

function renderCensus() {
  const isBanks = state.view === "banks";
  const rows = isBanks ? filterBanks() : filterHosts();
  const pageSize = state.pageSize;
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  if (state.page > pages) state.page = pages;
  const start = (state.page - 1) * pageSize;
  const slice = rows.slice(start, start + pageSize);

  $("#results-meta").innerHTML = `Showing <b>${fmt(rows.length)}</b> ${isBanks ? "banks" : "hosts"}${state.q ? ` matching “<b>${esc(state.q)}</b>”` : ""}${state.status !== "all" ? ` · filter: <b>${state.status}</b>` : ""}`;

  const wrap = $("#table-wrap");
  if (isBanks) {
    wrap.innerHTML = `
      <table>
        <thead><tr>
          <th>Bank</th><th>Born</th><th class="num">Hosts</th><th>Life</th>
          <th>DNSSEC</th><th>Registrant</th><th>First seen</th>
        </tr></thead>
        <tbody>
        ${slice.map((b) => {
          const open = state.expanded === b.d;
          const detail = open ? renderBankDetail(b) : "";
          return `<tr class="expandable" data-bank="${esc(b.d)}">
            <td class="domain">${open ? "▾" : "▸"} ${esc(b.d)}${b.ic ? ` <span class="ictag" title="${esc((b.ifn || "") + (b.ift ? " · " + b.ift : "") + (b.ifb ? " · " + b.ifb.toLocaleString("en-IN") + " branches" : ""))}">${esc(b.ic)}</span>` : ""}${b.reg === false ? ' <span class="badge dead" style="margin-left:4px">unregistered</span>' : ""}</td>
            <td class="dim mono" style="font-size:12.5px">${esc(b.created || "—")}</td>
            <td class="num"><b>${fmt(b.h)}</b></td>
            <td>${lifeBar(b)}</td>
            <td>${b.sig ? '<span class="sig">✓ signed</span>' : '<span class="sig no">—</span>'}</td>
            <td class="dim" style="font-size:12px; max-width:190px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap" title="${esc(b.regr)}">${esc(b.regr || "—")}</td>
            <td class="dim mono" style="font-size:12px">${esc(b.ourfirst || "—")}</td>
          </tr>${detail}`;
        }).join("")}
        </tbody>
      </table>`;
    wrap.querySelectorAll("tr.expandable").forEach((tr) => tr.addEventListener("click", (e) => {
      if (e.target.closest("a")) return;
      const d = tr.dataset.bank;
      state.expanded = state.expanded === d ? null : d;
      renderCensus();
    }));
  } else {
    wrap.innerHTML = `
      <table>
        <thead><tr>
          <th>Host</th><th>Bank</th><th>Status</th><th>First seen</th><th>Title</th><th class="num">Code</th>
        </tr></thead>
        <tbody>
        ${slice.map((h) => `<tr>
          <td class="domain"><a class="host-link" href="https://${esc(h.d)}/" target="_blank" rel="noopener">${esc(h.d)}</a></td>
          <td class="domain dim"><a class="host-link" data-banklink="${esc(h.a)}" href="javascript:void 0">${esc(h.a)}</a></td>
          <td>${statusBadge(h.s)}</td>
          <td class="dim mono" style="font-size:12px">${esc(h.f || "—")}</td>
          <td class="title-cell" title="${esc(h.t)}">${esc(h.t || "—")}</td>
          <td class="num dim mono" style="font-size:12px">${esc(h.c && h.c !== "0" ? h.c : "")}</td>
        </tr>`).join("")}
        </tbody>
      </table>`;
    wrap.querySelectorAll("[data-banklink]").forEach((a) => a.addEventListener("click", () => {
      state.q = a.dataset.banklink; state.status = "all"; state.page = 1;
      setView("banks"); state.sort = "hosts-desc"; syncControls(); renderCensus();
    }));
  }

  const pinfo = rows.length
    ? `${fmt(start + 1)}–${fmt(Math.min(start + pageSize, rows.length))} of ${fmt(rows.length)}`
    : "0 results";
  $("#pager").innerHTML = `
    <button id="pg-prev" ${state.page <= 1 ? "disabled" : ""}>← Prev</button>
    <span class="pinfo">page ${state.page} / ${pages} · ${pinfo}</span>
    <button id="pg-next" ${state.page >= pages ? "disabled" : ""}>Next →</button>`;
  const prev = $("#pg-prev"), next = $("#pg-next");
  if (prev) prev.addEventListener("click", () => { state.page--; renderCensus(); });
  if (next) next.addEventListener("click", () => { state.page++; renderCensus(); });
}

function renderBankDetail(b) {
  const hs = (state.byBank.get(b.d) || []).slice().sort((x, y) => ({ a: 0, s: 1, d: 2 }[x.s] - { a: 0, s: 1, d: 2 }[y.s]));
  const shown = hs.slice(0, 120);
  const more = hs.length - shown.length;
  const chips = shown.map((h) =>
    `<span class="hchip" title="${esc(h.t || "")}${h.f ? " · first seen " + esc(h.f) : ""}">
      <span class="dot ${h.s}"></span><a href="https://${esc(h.d)}/" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">${esc(h.d)}</a>
    </span>`).join("");
  return `<tr class="detail-row"><td colspan="7"><div class="detail-box">
    <div class="dh">${fmt(b.h)} hosts · ${b.a} alive · ${b.s} silent · ${b.dl} dead · created ${esc(b.created || "unknown")} · delegated ${b.del ? "yes" : "no"} · nameservers ${b.inz ? "in-zone" : "external/unknown"}</div>
    ${b.ic ? `<div class="dh ifsc-line">IFSC bank code <b class="mono">${esc(b.ic)}</b> · ${esc(b.ifn || "")}${b.ift ? " · " + esc(b.ift) : ""} · ${fmt(b.ifb)} branches · sample <span class="mono">${esc(b.ifs || "")}</span></div>` : ""}
    <div class="host-chips">${chips}${more > 0 ? `<span class="hchip">… ${fmt(more)} more (search to narrow)</span>` : ""}</div>
  </div></td></tr>`;
}

/* ---------- SVG bar charts ---------- */
function barChart(data, { color = "#1e3a5f", labelEvery = 2, height = 190, valueKey = "n", labelKey = "m" } = {}) {
  const W = 640, H = height, padL = 34, padR = 8, padT = 16, padB = 26;
  const iw = W - padL - padR, ih = H - padT - padB;
  const max = Math.max(...data.map((d) => d[valueKey]), 1);
  const step = iw / data.length;
  const bw = Math.max(4, step * 0.72);
  const niceMax = niceCeil(max);
  let out = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img">`;
  for (let i = 0; i <= 4; i++) {
    const y = padT + ih - (ih * i) / 4;
    const v = Math.round((niceMax * i) / 4);
    out += `<line class="gridline" x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}"/>`;
    out += `<text x="${padL - 6}" y="${y + 3}" text-anchor="end">${v >= 1000 ? (v / 1000) + "k" : v}</text>`;
  }
  data.forEach((d, i) => {
    const v = d[valueKey];
    const h = (v / niceMax) * ih;
    const x = padL + i * step + (step - bw) / 2;
    const y = padT + ih - h;
    out += `<rect class="bar" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="1.5" fill="${color}"><title>${esc(d[labelKey])}: ${fmt(v)}</title></rect>`;
    if (i % labelEvery === 0 || i === data.length - 1) {
      out += `<text x="${(x + bw / 2).toFixed(1)}" y="${H - 8}" text-anchor="middle">${esc(String(d[labelKey]).slice(2))}</text>`;
    }
  });
  out += `</svg>`;
  return out;
}

function niceCeil(n) {
  if (n <= 10) return 10;
  const p = Math.pow(10, Math.floor(Math.log10(n)));
  for (const m of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) {
    if (m * p >= n) return m * p;
  }
  return 10 * p;
}

function hbars(items, color = "#1e3a5f") {
  const max = Math.max(...items.map(([, n]) => n), 1);
  return `<div class="bars">${items.map(([lbl, n]) => `
    <div class="brow">
      <span class="bl" title="${esc(lbl)}">${esc(lbl)}</span>
      <span class="btrack"><span class="bfill" style="width:${(n / max) * 100}%; background:${color}"></span></span>
      <span class="bn">${fmt(n)}</span>
    </div>`).join("")}</div>`;
}

/* ---------- Timeline tab ---------- */
function renderTimeline() {
  const s = state.stats;
  const cpanelCount = ["cpanel", "webdisk", "cpcontacts", "cpcalendars"].reduce((sum, p) => {
    const row = s.top_prefixes.find(([k]) => k === p);
    return sum + (row ? row[1] : 0);
  }, 0);
  const births = s.births_by_month;
  const disc = s.discoveries_by_month;
  const peakBirth = births.reduce((a, b) => (b.n > a.n ? b : a));
  const peakDisc = disc.reduce((a, b) => (b.n > a.n ? b : a));
  $("#panel-timeline").innerHTML = `
    <div class="card">
      <h2>Birth certificates — <span style="color:var(--navy)">WHOIS registration dates</span></h2>
      <p class="card-sub">When each <code>X.bank.in</code> apex was created in the .bank.in registry, from WHOIS <code>created</code> fields: 1,569 registered apexes, 2025-06 → 2026-12. .bank.in opened for registration in 2025. Peak month: <b>${esc(peakBirth.m)}</b> with <b>${fmt(peakBirth.n)}</b> new banks.</p>
      <div class="chart">${barChart(births, { color: "#1c6b3d", labelEvery: 2 })}</div>
    </div>
    <div class="card">
      <h2>Our census first sighting — <span style="color:var(--navy)">discovery dates</span></h2>
      <p class="card-sub">When a host first appeared in the bank-in-domains probe ledger (daily git, Jun → Dec 2026). The June baseline holds everything known at census start; the August spike is the CT-log expansion. Peak: <b>${esc(peakDisc.m)}</b> with <b>${fmt(peakDisc.n)}</b> first-sightings. <i>Caveat: the ledger freezes each row's probe result at first sighting, so this is a discovery timeline, not a liveness-over-time timeline.</i></p>
      <div class="chart">${barChart(disc, { color: "#1e3a5f", labelEvery: 1 })}</div>
    </div>
    <div class="two-col">
      <div class="card">
        <h2>Where hosts live</h2>
        <p class="card-sub">Top hostname prefixes across all ${fmt(s.totals.hosts)} hosts. The cPanel quartet (cpanel, webdisk, cpcontacts, cpcalendars — ${fmt(cpanelCount)} hosts) are default cPanel subdomains left in DNS.</p>
        ${hbars(state.stats.top_prefixes.slice(0, 14))}
      </div>
      <div class="card">
        <h2>Who holds the most apexes</h2>
        <p class="card-sub">Registrant name on registered apexes (WHOIS). Most banks hold a single apex.</p>
        ${hbars(state.stats.top_registrants.slice(0, 12).map((r) => [r.name, r.n]), "#1c6b3d")}
      </div>
    </div>`;
}

/* ---------- Deaths tab ---------- */
function renderDeaths() {
  const s = state.stats;
  const deadHosts = state.hosts.filter((h) => h.s === "d").sort((a, b) => a.d.localeCompare(b.d));
  const silentBanks = s.trivia.silent_banks_top;
  $("#panel-deaths").innerHTML = `
    <div class="defs">
      <div class="def alive"><span class="dot"></span><span><b>Alive</b> — resolves now (captn3m0 live DNS, ${esc(s.snapshot)}) or in our probe.</span></div>
      <div class="def silent"><span class="dot"></span><span><b>Silent</b> — in the ever-seen corpus, no live address on the ${esc(s.snapshot)} recheck. Gone quiet, not declared dead.</span></div>
      <div class="def dead"><span class="dot"></span><span><b>Dead</b> — was probed alive in our ledger, now answers with no address (NXDOMAIN or empty response) on the ${esc(s.snapshot)} recheck. A confirmed death.</span></div>
    </div>
    <div class="card">
      <h2>Death registry <span class="count-pill">${fmt(deadHosts.length)} confirmed dead</span></h2>
      <p class="card-sub">Seen resolving in the bank-in-domains probe ledger, re-checked on <b>${esc(s.snapshot)}</b> and now answering with no address (NXDOMAIN or empty response). DNS has no death certificates — these are tombstones from the last recheck.</p>
      <div class="table-wrap" style="max-height:420px">
        <table>
          <thead><tr><th>Host</th><th>Bank</th><th>First seen</th><th>Status</th></tr></thead>
          <tbody>
          ${deadHosts.map((h) => `<tr>
            <td class="domain">${esc(h.d)}</td>
            <td class="domain dim">${esc(h.a)}</td>
            <td class="dim mono" style="font-size:12px">${esc(h.f || "—")}</td>
            <td>${statusBadge(h.s)}</td>
          </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <h2>Silent banks</h2>
      <p class="card-sub">Banks whose every known host is silent on the ${esc(s.snapshot)} check — ${fmt(state.stats.totals.banks)} banks total, ${fmt(s.trivia.silent_banks)} with zero alive hosts. Largest silent estates:</p>
      <div class="host-chips">
        ${silentBanks.map((b) => `<span class="hchip"><span class="dot s"></span>${esc(b.d)} <b>· ${b.n}</b></span>`).join("")}
      </div>
    </div>`;
}

/* ---------- Trivia tab ---------- */
function renderTrivia() {
  const s = state.stats;
  const t = s.trivia;
  const cpanel = ["cpanel", "webdisk", "cpcontacts", "cpcalendars"].reduce((sum, p) => {
    const row = s.top_prefixes.find(([k]) => k === p);
    return sum + (row ? row[1] : 0);
  }, 0);
  const mailish = ["mail", "webmail", "autodiscover", "autoconfig", "mx", "smtp"].reduce((sum, p) => {
    const row = s.top_prefixes.find(([k]) => k === p);
    return sum + (row ? row[1] : 0);
  }, 0);
  const cards = [
    ["IFSC anchored", fmt(s.ifsc ? s.ifsc.mapped_banks : 0), `${fmt(s.ifsc ? s.ifsc.distinct_codes : 0)} IFSC bank codes matched to .bank.in apexes, spanning ${fmt(s.ifsc ? s.ifsc.branches : 0)} IFSC branch records.`],
    ["Oldest bank", t.oldest.d, `Born <b>${esc(t.oldest.c)}</b> — first .bank.in registration in the WHOIS set.`],
    ["Newest bank", t.newest.d, `Born <b>${esc(t.newest.c)}</b> — the most recent birth certificate.`],
    ["Biggest estate", fmt(t.biggest_estate.n), `<b>${esc(t.biggest_estate.d)}</b> alone holds ${fmt(t.biggest_estate.n)} hosts — ${(100 * t.biggest_estate.n / s.totals.hosts).toFixed(1)}% of the whole namespace.`],
    ["Longest hostname", "", `<span class="t-figure mono">${esc(t.longest_hostname.d)}</span><span class="t-desc">${t.longest_hostname.n} characters — the deepest DNS name in the namespace.</span>`],
    ["Median estate", fmt(t.median_hosts_per_bank), `hosts per bank — the typical bank has a tiny footprint.`],
    ["One-host banks", fmt(t.single_host_banks), `banks have exactly one known host.`],
    ["Default cPanel silhouettes", fmt(cpanel), `hosts are cPanel defaults (cpanel, webdisk, cpcontacts, cpcalendars) that still resolve.`],
    ["Mail furniture", fmt(mailish), `hosts are mail-related prefixes (mail, webmail, autodiscover, autoconfig, mx, smtp).`],
    ["Unregistered ghosts", fmt(t.ghost_apexes.length), `apexes seen in CT/wild but absent from .bank.in WHOIS — never registered, or dropped.`, t.ghost_apexes],
    ["Only our census sees them", fmt(t.ours_only_apexes.length), `apexes present in our ledger but not in captn3m0's registry list.`, t.ours_only_apexes],
  ];
  $("#panel-trivia").innerHTML = `
    <div class="trivia-grid">
      ${cards.map(([k, figure, desc, list]) => `
      <div class="tcard ${list ? "wide" : ""}">
        <span class="t-kicker">${esc(k)}</span>
        ${figure ? `<span class="t-figure">${figure}</span>` : ""}
        ${desc.startsWith("<span") ? desc : `<span class="t-desc">${desc}</span>`}
        ${Array.isArray(list) ? `<div class="pill-list">${list.map((x) => `<span class="pl">${esc(x)}</span>`).join("")}</div>` : ""}
      </div>`).join("")}
    </div>`;
}


/* ---------- Reports tab ---------- */
function renderReports() {
  const r = state.reports;
  if (!r) return;
  const d = r.dnssec, te = r.testestates, hg = r.httpsgap, ho = r.hosting;
  const bars = d.by_type.filter((t) => t.n >= 3).map((t) => `
    <div class="rbar">
      <span class="rlab">${esc(t.type)}</span>
      <span class="rtrack"><span class="rfill" style="width:${Math.max(2, t.pct)}%"></span></span>
      <span class="rval">${t.signed}/${t.n} · ${t.pct}%</span>
    </div>`).join("");
  const mini = (head, rows) => `<table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>`;
  const unsRows = d.largest_unsigned.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="dim">${esc(x.t || "—")}</td><td class="num">${fmt(x.h)}</td></tr>`).join("");
  const cntRows = (rows) => rows.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="num">${fmt(x.n)}</td></tr>`).join("");
  const prefixChips = ho.prefixes.map((x) => `<span class="hchip"><b>${esc(x.p)}</b> · ${fmt(x.n)}</span>`).join("");
  const scoreRows = r.scoreboard.map((x) => `<tr>
      <td class="domain">${esc(x.d)}</td>
      <td class="dim">${esc(x.t || "—")}</td>
      <td class="num">${fmt(x.h)}</td>
      <td>${x.signals.map((s) => `<span class="sigchip">${esc(s)}</span>`).join(" ")}</td>
    </tr>`).join("");

  $("#panel-reports").innerHTML = `
    <div class="card">
      <h2>DNSSEC gap <span class="count-pill">${d.pct}% signed</span></h2>
      <p class="card-sub">DNSSEC lets a resolver verify that a bank's DNS answer was not tampered with — without it, DNS spoofing can redirect customers to a look-alike site. ${fmt(d.signed)} of ${fmt(d.registered)} registered apexes sign their zone; ${fmt(d.unsigned_banks)} do not. Coverage by institution type:</p>
      <div class="rbars">${bars}</div>
      <h3 class="rsub-h">Largest unsigned estates</h3>
      <div class="table-wrap" style="max-height:250px">${mini(["Bank", "Type", "Hosts"], unsRows)}</div>
    </div>

    <div class="card">
      <h2>Public test estates <span class="count-pill">${fmt(te.hosts)} hosts · ${te.banks} banks</span></h2>
      <p class="card-sub">Alive hosts whose name carries a test/UAT/dev token — staging portals, test APIs and pre-production apps resolving in public DNS. Test environments typically run older code with weaker controls; they are a routine target for attackers and a gap RBI/CERT-In guidance tells banks to keep segregated from production. Counted here: DNS-resolving hosts with a label containing “uat” or a label token in test/testing/stage/staging/qa/sit/dev/demo/sandbox/sbx/preprod.</p>
      <div class="table-wrap" style="max-height:250px">${mini(["Bank", "Test hosts"], cntRows(te.top))}</div>
    </div>

    <div class="card">
      <h2>HTTPS gap <span class="count-pill">${fmt(hg.gap)} of ${fmt(hg.probed)} probed</span></h2>
      <p class="card-sub">Hosts our probe ledger saw resolving in DNS where an HTTPS request did not succeed — plaintext HTTP or a broken certificate. ${hg.banks} banks affected. Browsers warn before loading these, but any form or login sent over the wire travels unencrypted.</p>
      <div class="table-wrap" style="max-height:250px">${mini(["Bank", "No-HTTPS hosts"], cntRows(hg.top))}</div>
    </div>

    <div class="card">
      <h2>Default hosting hostnames <span class="count-pill">${fmt(ho.hosts)} hosts · ${ho.banks} banks</span></h2>
      <p class="card-sub">Alive hosts left on stock hosting and mail-detection names — cPanel, webmail, autodiscover and friends. Each is a default install surface: unpatched control panels are continuously scanned and attacked. Breakdown by prefix:</p>
      <div class="host-chips" style="margin-bottom:12px">${prefixChips}</div>
      <div class="table-wrap" style="max-height:250px">${mini(["Bank", "Default hosts"], cntRows(ho.top))}</div>
    </div>

    <div class="card">
      <h2>Hygiene scoreboard <span class="count-pill">worst ${r.scoreboard.length} banks</span></h2>
      <p class="card-sub">Banks carrying the most independent hygiene warnings at once — no DNSSEC, public test hosts, no-HTTPS hosts, default hostnames.</p>
      <div class="table-wrap" style="max-height:520px">
        <table><thead><tr><th>Bank</th><th>Type</th><th>Hosts</th><th>Signals</th></tr></thead>
        <tbody>${scoreRows}</tbody></table>
      </div>
    </div>

    <p class="rnote">Reports regenerate on every refresh (${esc(r.date || state.stats.snapshot)}). Method: ${esc(r.method.testestates || "")}</p>`;
}

/* ---------- About tab ---------- */
function renderAbout() {
  const s = state.stats;
  const t = s.totals;
  const r = state.reports;
  $("#panel-about").innerHTML = `
    <div class="card about">
      <h2>Why this exists</h2>
      <p><code>.bank.in</code> is the de-facto namespace for Indian banking on the web — every bank, cooperative and payments bank hangs its internet presence off it. RBI's IDRBT runs the exclusive registry (<span class="mono">registrar.idrbt.ac.in</span>), yet no registry publishes a complete list of what lives in the zone. In 2026 we mapped the namespace and published the <a href="https://cyber.cashlessconsumer.in/pages/bank-in-report.html">.bank.in Security Audit</a> (reviewed 2026-12-04): 4,199 <code>.bank.in</code> hosts probed, 1,680 resolving, more than 80 bank UAT environments exposed in public DNS, and prefix collisions on the global <code>.bank</code> fTLD (<code>sbi.bank</code> is not SBI India). It turned an unmapped attack surface into flat, open data. The same measurement, run daily here, now reports ${fmt(r ? r.testestates.hosts : 0)} test/UAT hosts resolving in public DNS, ${fmt(r ? r.httpsgap.gap : 0)} hosts that resolve but do not serve HTTPS, and ${fmt(r ? r.dnssec.unsigned_banks : 0)} banks whose zones are not DNSSEC-signed.</p>
      <p>The companion <a href="https://bankin-report.cashlessconsumer.in/">IDRBT registry investigation</a> found 33+ unauthenticated API endpoints on the registrar portal exposing 5,576 user records with bcrypt hashes, phantom domains, 40% of the namespace without DMARC, and data-residency violations; CERT-In confirmed the vulnerability fixed on 25 June 2026. That is the structural problem this registry stays watching: <b>the record of who holds a bank's name should not be private, and it should not go stale.</b></p>
      <p>A one-off audit is a photograph. This is the time-lapse — a daily census of which bank domains are born, alive, silent or gone. A consumer can look up their bank and see its public footprint: how many hosts, any public test portal, any zone unsigned, any host that quietly died.</p>
    </div>

    <div class="card about">
      <h2>What's in the registry</h2>
      <ul>
        <li><b>Census</b> — every apex bank and every host: WHOIS birth date, DNSSEC signature, registrant, IFSC identity (bank code, name, type, branch count), first seen in our ledger, live/silent/dead status.</li>
        <li><b>Active banks</b> — the canonical active-bank master (<code>master/</code>): RBI-listed banks joined to the IFSC directory and the <code>.bank.in</code> census, with category, IFSC codes, branch footprint by state, apexes, websites and host counts. Open match gaps feed the <a href="review.html">Review → PR</a> queue.</li>
        <li><b>Timeline</b> — registrations by month (WHOIS <code>created</code>), discoveries by month, top hostname prefixes and registrants.</li>
        <li><b>Death registry</b> — hosts that resolved in our ledger and now answer with no address at the daily recheck; banks whose every host is silent.</li>
        <li><b>Reports</b> — DNSSEC gap by institution type, public test/UAT estates, HTTPS gap, default hosting hostnames (cPanel, webmail, autodiscover…), hygiene scoreboard.</li>
        <li><b>Trivia</b> — oldest and newest banks, biggest estate, longest hostname, default-panel silhouettes, unregistered ghosts.</li>
      </ul>
    </div>

    <div class="card about">
      <h2>How it's built</h2>
      <p><b>Sources.</b> The <a href="https://github.com/CCAgentOrg/bank-in-domains">bank-in-domains</a> daily probe ledger (our DNS + HTTPS probes, ~${fmt(t.our_dns)} resolving hosts) · <a href="https://github.com/captn3m0/bank.in">captn3m0/bank.in</a> (WHOIS/delegation registry, passive hostname corpus, live DNS snapshot) · <a href="https://github.com/razorpay/ifsc">razorpay/ifsc</a> (IFSC bank directory, ${fmt(s.ifsc ? s.ifsc.branches : 0)} branch records) for bank identity. First-seen dates come from the bank-in-domains git history (Jun–Dec 2026).</p>
      <p><b>Refresh.</b> A GitHub Actions workflow rebuilds the registry daily at 04:00 UTC (09:30 IST) from the fresh probe ledger, re-checks suspect deaths with DNS, and republishes the JSON. This snapshot: <b>${esc(s.snapshot)}</b> — ${fmt(t.hosts)} hosts across ${fmt(t.banks)} banks (${fmt(t.banks_registered)} registered).</p>
      <p><b>Definitions.</b> <b>Alive</b> — resolves now (captn3m0 live DNS) or in our probe ledger. <b>Silent</b> — in the ever-seen corpus, no live address at the latest recheck. <b>Dead</b> — probed resolving earlier, now answers with no address (NXDOMAIN, or empty answer after an AAAA check) at the latest recheck. DNS has no death certificates; these tombstones are the closest thing.</p>
      <p><b>Method.</b> Passive and read-only: public DNS queries and single GET/HEAD probes. No authentication is bypassed, no data is modified, no personal data is collected or published.</p>
    </div>

    <div class="card about">
      <h2>What this is not</h2>
      <p>Not a vulnerability scan, not an audit opinion, and not affiliated with RBI, IDRBT or the IBA. Findings are DNS observations, not proof a system is secure or insecure. If a number here is wrong, or a host state has changed, open an issue on the data repo — corrections are acknowledged in the record.</p>
      <p class="about-links"><a href="https://cyber.cashlessconsumer.in/pages/bank-in-report.html">Read the .bank.in Security Audit →</a> · <a href="https://bankin-report.cashlessconsumer.in/">IDRBT registry investigation →</a> · <a href="https://github.com/CCAgentOrg/bank-registry">Source for this site →</a></p>
    </div>`;
}

/* ---------- Active-bank master tab ---------- */
function loadMaster() {
  if (state.master || state.masterLoading) return;
  state.masterLoading = true;
  $("#panel-master").innerHTML = `<div class="card"><h2>Active-bank master</h2><p class="card-sub">Loading active-bank register…</p></div>`;
  Promise.all([
    fetch("master/summary.json").then((r) => r.json()),
    fetch("master/active-banks.json").then((r) => r.json()),
  ]).then(([summary, act]) => {
    state.master = { summary, banks: act.banks, snapshot: act.snapshot };
    state.masterLoading = false;
    if (state.tab === "master") renderMaster();
  }).catch((e) => {
    state.masterLoading = false;
    $("#panel-master").innerHTML = `<div class="card"><h2>Active-bank master</h2><p class="card-sub">Could not load master data: ${esc(e.message)}</p></div>`;
  });
}

function masterCatLabels(banks) {
  const m = {};
  for (const b of banks) m[b.category] = b.category_label || b.category;
  return m;
}

function filterMaster() {
  const banks = state.master.banks;
  const toks = state.mQ.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const rows = banks.filter((b) => {
    if (state.mCat !== "all" && b.category !== state.mCat) return false;
    if (toks.length) {
      const hay = [b.name, b.rbi_name || "", (b.aliases || []).join(" "), (b.ifsc_codes || []).join(" "), (b.apexes || []).join(" ")].join(" ").toLowerCase();
      if (!toks.every((t) => hay.includes(t))) return false;
    }
    return true;
  });
  const cmp = {
    "branches-desc": (x, y) => (y.ifsc_branches || 0) - (x.ifsc_branches || 0) || x.name.localeCompare(y.name),
    "hosts-desc": (x, y) => (y.hosts || 0) - (x.hosts || 0) || x.name.localeCompare(y.name),
    "apexes-desc": (x, y) => (y.apexes || []).length - (x.apexes || []).length || x.name.localeCompare(y.name),
    "name-asc": (x, y) => x.name.localeCompare(y.name),
  }[state.mSort];
  rows.sort(cmp);
  return rows;
}

function renderMaster() {
  const m = state.master;
  if (!m) return;
  const s = m.summary, banks = m.banks;
  const labels = masterCatLabels(banks);
  const cats = Object.entries(s.by_category || {}).sort((a, b) => b[1] - a[1]);
  const q = s.queue || {};
  const qn = Object.values(q).reduce((a, b) => a + b, 0);

  $("#panel-master").innerHTML = `
    <div class="card">
      <h2>Active-bank master <span class="count-pill">${fmt(s.banks)} active banks</span></h2>
      <p class="card-sub">Canonical register of active Indian banks — RBI's List of Banks in India joined to the razorpay/ifsc directory and the <code>.bank.in</code> census. One record per bank: category, IFSC codes, branch footprint by state, apexes, websites, host counts. Snapshot <b>${esc(m.snapshot || s.snapshot)}</b>.</p>
      <div class="mgrid">
        <div class="mcell"><span class="n">${fmt(s.banks)}</span><span class="l">active banks</span></div>
        <div class="mcell"><span class="n">${fmt(s.rbi_listed)}</span><span class="l">RBI-listed</span></div>
        <div class="mcell"><span class="n">${fmt(s.with_ifsc)}</span><span class="l">with IFSC</span></div>
        <div class="mcell"><span class="n">${fmt(s.with_apex)}</span><span class="l">with .bank.in apex</span></div>
        <div class="mcell"><span class="n">${fmt(s.ifsc_codes)}</span><span class="l">IFSC codes</span></div>
        <div class="mcell"><span class="n">${fmt(qn)}</span><span class="l">in review queue</span></div>
      </div>
      <p class="card-sub" style="margin-bottom:0">${cats.map(([c, n]) => `<b>${fmt(n)}</b> ${esc(labels[c] || c)}`).join(" · ")}</p>
      <p style="margin:10px 0 0;font-size:13px"><a href="review.html">Review open matches → raise PR</a> — ${fmt(q.apex_review || 0)} apex matches, ${fmt(q.apex_unmatched || 0)} unmatched apexes, ${fmt(q.rbi_bank_unmatched || 0)} unbound RBI banks, ${fmt(q.ifsc_orphan || 0)} orphan IFSC codes.</p>
    </div>
    <div class="controls">
      <input id="m-search" type="search" autocomplete="off" spellcheck="false" placeholder="Search ${fmt(s.banks)} active banks — name, IFSC code, apex…">
      <select id="m-sort" aria-label="Sort">
        <option value="branches-desc">Most branches</option>
        <option value="hosts-desc">Most hosts</option>
        <option value="apexes-desc">Most apexes</option>
        <option value="name-asc">Name A→Z</option>
      </select>
    </div>
    <div id="m-chips" class="chips"></div>
    <div id="m-meta" class="meta"></div>
    <div id="m-wrap" class="table-wrap"></div>
    <div id="m-pager" class="pager"></div>`;

  $("#m-search").value = state.mQ;
  $("#m-search").addEventListener("input", (e) => { state.mQ = e.target.value; state.mPage = 1; renderMasterList(); });
  $("#m-sort").addEventListener("change", (e) => { state.mSort = e.target.value; state.mPage = 1; renderMasterList(); });
  $("#m-sort").value = state.mSort;
  renderMasterList();
}

function renderMasterList() {
  const m = state.master;
  if (!m) return;
  const banks = m.banks;
  const labels = masterCatLabels(banks);
  const counts = {};
  for (const b of banks) counts[b.category] = (counts[b.category] || 0) + 1;
  const chips = [["all", "All", banks.length]]
    .concat(Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([c, n]) => [c, labels[c] || c, n]));
  const chipsEl = $("#m-chips");
  chipsEl.innerHTML = chips.map(([k, lbl, n]) =>
    `<button class="chip ${state.mCat === k ? "on" : ""}" data-cat="${esc(k)}">${esc(lbl)} <span class="n">${fmt(n)}</span></button>`).join("");
  chipsEl.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => {
    state.mCat = c.dataset.cat; state.mPage = 1; renderMasterList();
  }));

  const rows = filterMaster();
  const pageSize = 50;
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  if (state.mPage > pages) state.mPage = pages;
  const start = (state.mPage - 1) * pageSize;
  const slice = rows.slice(start, start + pageSize);

  $("#m-meta").innerHTML = `Showing <b>${fmt(rows.length)}</b> active banks${state.mQ ? ` matching “<b>${esc(state.mQ)}</b>”` : ""}${state.mCat !== "all" ? ` · <b>${esc(labels[state.mCat] || state.mCat)}</b>` : ""}`;

  const wrap = $("#m-wrap");
  wrap.innerHTML = `
    <table>
      <thead><tr>
        <th>Bank</th><th>Category</th><th>IFSC codes</th><th class="num">Branches</th><th class="num">Apexes</th><th class="num">Hosts</th><th>Website</th>
      </tr></thead>
      <tbody>
      ${slice.map((b) => {
        const open = state.mExpanded === b.id;
        const aps = b.apexes || [];
        const codes = b.ifsc_codes || [];
        const web = (b.websites || []).find((w) => /^https?:\/\//i.test(w)) || "";
        return `<tr class="expandable" data-id="${esc(b.id)}">
          <td class="domain">${open ? "▾" : "▸"} ${esc(b.name)}${b.rbi_listed ? ' <span class="ictag" title="Listed in RBI List of Banks in India">RBI</span>' : ""}</td>
          <td class="dim" style="font-size:12px">${esc(b.category_label || b.category)}</td>
          <td>${codes.map((c) => `<span class="ictag" style="margin-left:0">${esc(c)}</span>`).join(" ") || "—"}</td>
          <td class="num"><b>${fmt(b.ifsc_branches || 0)}</b></td>
          <td class="num">${fmt(aps.length)}</td>
          <td class="num">${fmt(b.hosts || 0)}</td>
          <td class="dim" style="font-size:12px">${web ? `<a href="${esc(web)}" target="_blank" rel="noopener">${esc(web.replace(/^https?:\/\//, "").replace(/\/$/, ""))}</a>` : "—"}</td>
        </tr>${open ? masterDetail(b) : ""}`;
      }).join("")}
      </tbody>
    </table>`;

  wrap.querySelectorAll("tr.expandable").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.closest("a")) return;
    state.mExpanded = state.mExpanded === tr.dataset.id ? null : tr.dataset.id;
    renderMasterList();
  }));

  const pinfo = rows.length
    ? `${fmt(start + 1)}–${fmt(Math.min(start + pageSize, rows.length))} of ${fmt(rows.length)}`
    : "0 results";
  $("#m-pager").innerHTML = `
    <button id="mp-prev" ${state.mPage <= 1 ? "disabled" : ""}>← Prev</button>
    <span class="pinfo">page ${state.mPage} / ${pages} · ${pinfo}</span>
    <button id="mp-next" ${state.mPage >= pages ? "disabled" : ""}>Next →</button>`;
  const prev = $("#mp-prev"), next = $("#mp-next");
  if (prev) prev.addEventListener("click", () => { state.mPage--; renderMasterList(); });
  if (next) next.addEventListener("click", () => { state.mPage++; renderMasterList(); });
}

function masterDetail(b) {
  const states = Object.entries(b.ifsc_states || {}).sort((a, c) => c[1] - a[1]).slice(0, 8);
  const aps = b.apexes || [];
  const aliases = b.aliases || [];
  const web = (b.websites || []).filter((w) => /^https?:\/\//i.test(w));
  return `<tr class="detail-row"><td colspan="7"><div class="detail-box">
    <div class="dh">${fmt(b.ifsc_branches || 0)} IFSC branches${(b.ifsc_codes || []).length ? ` · code${(b.ifsc_codes || []).length > 1 ? "s" : ""} <b class="mono">${esc((b.ifsc_codes || []).join(", "))}</b>` : ""}${b.rbi_name ? ` · RBI name: ${esc(b.rbi_name)}` : ""}${aliases.length ? ` · aliases: ${esc(aliases.slice(0, 4).join("; "))}` : ""}</div>
    ${aps.length ? `<div class="dh ifsc-line">.bank.in apexes<div class="host-chips" style="margin-top:4px">${aps.map((a) => `<span class="hchip"><a href="https://${esc(a)}/" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">${esc(a)}</a></span>`).join("")}</div></div>` : ""}
    ${states.length ? `<div class="dh ifsc-line">Top states by branches: ${states.map(([st, n]) => `${esc(st)} <b>${fmt(n)}</b>`).join(" · ")}</div>` : ""}
    ${web.length ? `<div class="dh ifsc-line">Websites: ${web.map((w) => `<a href="${esc(w)}" target="_blank" rel="noopener">${esc(w)}</a>`).join(" · ")}</div>` : ""}
    <div class="dh ifsc-line">${fmt(b.hosts || 0)} hosts in census · ${fmt(b.hosts_alive || 0)} alive${b.first_seen ? ` · first seen ${esc(b.first_seen)}` : ""}</div>
  </div></td></tr>`;
}

/* ---------- Wiring ---------- */
function wire() {
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  document.querySelectorAll("#view-seg button").forEach((b) => b.addEventListener("click", () => {
    state.status = "all"; state.sort = b.dataset.view === "banks" ? "hosts-desc" : "name-asc"; state.expanded = null;
    setView(b.dataset.view);
  }));
  $("#search").addEventListener("input", (e) => {
    state.q = e.target.value.trim();
    state.page = 1;
    renderCensus();
  });
  $("#sort").addEventListener("change", (e) => { state.sort = e.target.value; state.page = 1; renderCensus(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !/input|textarea|select/i.test(document.activeElement.tagName)) {
      e.preventDefault(); switchTab("census"); $("#search").focus();
    }
  });
}

init();
