/* bank.in Birth & Death Registry — static, no deps */
let savedPersona = "customer";
try { savedPersona = localStorage.getItem("bankregistry.persona") || "customer"; } catch (e) {}
const state = {
  stats: null, banks: [], hosts: [], byBank: new Map(),
  tab: "overview",
  persona: savedPersona,
  view: "banks",
  q: "",
  status: "all",
  sort: "hosts-desc",
  page: 1,
  pageSize: 50,
  expanded: null,
  master: null,
  masterSummary: null,
  probes: null,
  masterLoading: false,
  lookup: null, lookupLoading: false, bankQ: "", bankSel: null,
  incidents: null, incidentsLoading: false,
  bankApex: null, browseLetter: "all", browseShown: 80, browseOthersShown: 20,
  mQ: "", mCat: "all", mSort: "branches-desc", mPage: 1, mExpanded: null,
  changes: null, states: null, alerts: null, sState: null,
  bankFacts: null,
};

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => Number(n).toLocaleString("en-IN");
const STATUS_LABEL = { a: "alive", s: "silent", d: "dead" };

/* Plain-language explanations for every technical check (rendered in the ? popup). */
const HELP = {
  dmarc: ["DMARC", "An email rulebook that tells Gmail, Outlook and other mail services what to do when a message claims to be from your bank but fails authenticity checks. p=reject blocks it; p=quarantine spam-files it; p=none only watches."],
  spf: ["SPF", "SPF lists which servers are allowed to send email for a bank's domain. A record ending in -all tells receivers to reject everyone else; ~all only soft-fails."],
  dkim: ["DKIM", "DKIM attaches a digital signature to outgoing email so the receiver can verify the message really came from the bank's server."],
  mta_sts: ["MTA-STS", "MTA-STS tells other mail servers to deliver mail to this bank only over an encrypted connection."],
  tls_rpt: ["TLS-RPT", "TLS-RPT is a reporting address where mail servers send alerts when an encrypted mail connection fails."],
  dane: ["DANE", "DANE publishes the bank's mail-server certificate in DNS, so a sender can verify it is talking to the right mail server."],
  bimi: ["BIMI", "BIMI lets a verified bank show its logo next to the sender name in supporting inboxes."],
  dnssec: ["DNSSEC", "A tamper-proof signature on a domain's DNS records. It lets your device verify that the address it got really belongs to the bank, not a look-alike site someone redirected it to."],
  dnssec_chain: ["DNSSEC chain", "The chain of trust from the .bank.in parent down to the bank's own signed DNS records. A broken chain fails closed — resolvers reject the answers."],
  testestates: ["Test / UAT estates", "Hostnames like uat.bank.in or staging... that resolve on the public internet. They are pre-production systems, often running older code with weaker controls — a routine target for attackers."],
  httpsgap: ["HTTPS gap", "Hosts that resolve in DNS (they have an address) but did not answer a secure HTTPS request. A visitor would get a warning or an unencrypted connection."],
  hosting: ["Default hosting hostnames", "Stock hostnames left from hosting control panels — cpanel, webdisk, webmail, autodiscover and friends. Each is a well-known attack surface."],
  exposed: ["Exposed files", "We ask the web server for a few well-known config/backup paths (like /.env or /.git/config) with a plain read-only GET. A hit means the server returned a file matching the expected shape. Contents are never stored."],
  scoreboard: ["Hygiene scoreboard", "Banks carrying the most independent warnings at the same time — e.g. no DNSSEC, test hosts in public DNS, hosts without HTTPS, default hosting names."],
  caa: ["CAA records", "CAA says which certificate authorities are allowed to issue HTTPS certificates for a domain. Without it, any authority could issue a certificate that impersonates the bank."],
  ipv6: ["IPv6", "The newer internet address system. An AAAA record gives a host an IPv6 address."],
  ns: ["Nameserver spread", "How many DNS servers answer for a domain. One or zero nameservers is fragile: if it fails, the whole domain disappears."],
  cname: ["Dangling CNAME", "A CNAME points one hostname to another name. 'Dangling' means the target no longer exists — someone could register it and take over the bank's hostname (a subdomain takeover)."],
  header_grade: ["Security header grade", "Websites can send instructions with each page (HSTS, CSP, X-Frame-Options and others). We grade them A–F. A good grade lowers the risk of script injection and clickjacking."],
  hsts: ["HSTS", "HSTS tells browsers to always use HTTPS for this site — even if a link says http:// — so a downgrade attack can't happen."],
  certs: ["TLS certificates", "A certificate proves a website's identity. Expired certificates or wrong names cause browser warnings and train users to click through them."],
  cookies: ["Cookie flags", "Cookies store session data. Without Secure, HttpOnly and SameSite flags they can be stolen or misused."],
  trackers: ["Third-party scripts", "External scripts loaded by the page (analytics, ads, trackers). Each one is another company that can see some visitor data."],
  dormant: ["Dormant apex lockdown", "A domain that doesn't send mail should still be locked (DMARC reject, SPF -all) so spammers can't use its reputation to send fake mail."],
  ifsc: ["IFSC code", "The 11-character code printed on a cheque leaf. The first four letters identify the bank (HDFC, SBIN), the fifth is 0, and the rest identify the branch."],
  kundli: ["Bank Kundli", "A one-page record for a single .bank.in domain: its birth date, hosts, trust checks and probe results."],
  lifecycle: ["Alive / silent / dead", "Alive: resolves today. Silent: seen before but no answer at the latest check. Dead: used to resolve, now answers with no address (NXDOMAIN). DNS has no death certificates — these are the closest."],
};
const qh = (key) => HELP[key]
  ? `<button type="button" class="qhelp" data-help="${esc(key)}" aria-label="What does this mean?">?</button>`
  : "";

/* ---------- Permalinks: URL <-> view state ---------- */
const CENSUS_SORTS = {
  banks: ["hosts-desc", "name-asc", "created-desc", "created-asc", "first-desc", "first-asc"],
  hosts: ["name-asc", "first-desc", "first-asc", "status"],
};
const CENSUS_STATUS = ["all", "alive", "silent", "dead", "signed"];
const MASTER_SORTS = ["branches-desc", "hosts-desc", "apexes-desc", "name-asc"];

function parseBankRegistryUrl() {
  const p = new URLSearchParams(location.search);
  const hash = location.hash.replace(/^#/, "");
  const validTab = (t) => !!t && !!document.getElementById(`panel-${t}`);
  const tabParam = p.get("tab");
  const tab = validTab(tabParam) ? tabParam : (validTab(hash) ? hash : "overview");
  const viewParam = p.get("view");
  const view = viewParam === "hosts" ? "hosts" : "banks";
  const sortParam = p.get("sort");
  const sort = sortParam && CENSUS_SORTS[view].includes(sortParam)
    ? sortParam
    : (view === "hosts" ? "name-asc" : "hosts-desc");
  const statusParam = p.get("status");
  const msortParam = p.get("msort");
  const u = {
    tab,
    hasTabParam: !!tabParam,
    bank: p.get("bank"),
    apex: p.get("apex"),
    q: p.get("q"),
    view,
    viewSet: viewParam === "hosts" || viewParam === "banks",
    sort,
    status: CENSUS_STATUS.includes(statusParam) ? statusParam : "all",
    page: Math.max(1, parseInt(p.get("page") || "1", 10) || 1),
    expanded: p.get("expanded"),
    state: p.get("state"),
    mq: p.get("mq"),
    mcat: p.get("mcat"),
    msort: MASTER_SORTS.includes(msortParam) ? msortParam : "branches-desc",
    mpage: Math.max(1, parseInt(p.get("mpage") || "1", 10) || 1),
    mexpanded: p.get("mexpanded"),
  };
  if (u.q != null && u.tab === "overview" && !u.hasTabParam) u.tab = "census";
  if (u.bank || u.apex) u.tab = "bank";
  return u;
}

function applyUrlState(u) {
  if (u.tab === "bank") {
    state.bankSel = u.bank || null;
    state.bankApex = u.apex || null;
    state.bankQ = (u.bank || u.apex) ? "" : (u.q != null ? u.q.trim() : "");
  } else if (u.q != null) {
    state.q = u.q.trim();
  }
  if (u.tab === "census") {
    state.view = u.view;
    state.status = u.status;
    state.sort = u.sort;
    state.page = u.page;
    state.expanded = u.expanded || null;
  }
  if (u.state != null) state.sState = u.state;
  state.mQ = u.mq || "";
  state.mCat = u.mcat || "all";
  state.mSort = u.msort;
  state.mPage = u.mpage;
  state.mExpanded = u.mexpanded || null;
  return u.tab;
}

function syncUrl(push) {
  if (!state._urlReady) return;
  const p = new URLSearchParams();
  const tab = state.tab;
  if (tab !== "overview") p.set("tab", tab);
  if (tab === "bank") {
    if (state.bankSel) p.set("bank", state.bankSel);
    else if (state.bankQ.trim()) p.set("q", state.bankQ.trim());
    if (state.bankApex) p.set("apex", state.bankApex);
  } else if (tab === "census") {
    if (state.view === "hosts") p.set("view", "hosts");
    if (state.q.trim()) p.set("q", state.q.trim());
    if (state.status !== "all") p.set("status", state.status);
    if (state.sort) p.set("sort", state.sort);
    if (state.page > 1) p.set("page", state.page);
    if (state.expanded) p.set("expanded", state.expanded);
  } else if (tab === "states") {
    if (state.sState) p.set("state", state.sState);
  } else if (tab === "master") {
    if (state.mQ.trim()) p.set("mq", state.mQ.trim());
    if (state.mCat && state.mCat !== "all") p.set("mcat", state.mCat);
    if (state.mSort && state.mSort !== "branches-desc") p.set("msort", state.mSort);
    if (state.mPage > 1) p.set("mpage", state.mPage);
    if (state.mExpanded) p.set("mexpanded", state.mExpanded);
  }
  const qs = p.toString();
  const url = location.pathname + (qs ? "?" + qs : "");
  const cur = location.pathname + location.search;
  if (url === cur) return;
  if (push) history.pushState(null, "", url);
  else history.replaceState(null, "", url);
}

function renderTabFromState() {
  if (state.tab === "census") { syncControls(); renderCensus(); }
  else if (state.tab === "states") renderStates();
  else if (state.tab === "master" && state.master) renderMaster();
  else if (state.tab === "bank") { if (state.lookup) renderBankPanel(); else loadLookup(); loadIncidents(); }
}

function copyCurrentUrl(btn) {
  const url = location.href;
  const done = () => {
    if (!btn) return;
    const old = btn.dataset.label || btn.innerHTML;
    btn.dataset.label = old;
    btn.textContent = "Copied ✓";
    setTimeout(() => { btn.innerHTML = old; }, 1500);
  };
  const fallback = () => {
    const t = document.createElement("textarea");
    t.value = url; t.style.position = "fixed"; t.style.opacity = "0";
    document.body.appendChild(t); t.select();
    try { document.execCommand("copy"); done(); } catch (e) {}
    t.remove();
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(url).then(done).catch(fallback);
  } else fallback();
}

function wirePermalinks() {
  window.addEventListener("popstate", () => {
    const u = parseBankRegistryUrl();
    state._urlReady = false;
    const tab = applyUrlState(u);
    state.tab = tab;
    renderTabFromState();
    switchTab(tab, false);
    state._urlReady = true;
  });
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-copyurl]");
    if (b) copyCurrentUrl(b);
  });
}

async function init() {
  const opt = (u) => fetch(u).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const [stats, banks, hosts, reports, changes, states, alerts, masterSummary, bankFacts] = await Promise.all([
    fetch("data/stats.json").then((r) => r.json()),
    fetch("data/banks.json").then((r) => r.json()),
    fetch("data/hosts.json").then((r) => r.json()),
    fetch("data/reports.json").then((r) => r.json()),
    opt("data/changes.json"),
    opt("data/ifsc_states.json"),
    opt("data/alerts.json"),
    opt("master/summary.json"),
    opt("data/bank-facts.json"),
  ]);
  state.stats = stats;
  state.banks = banks;
  state.hosts = hosts;
  state.reports = reports;
  state.changes = changes;
  state.states = states;
  state.alerts = alerts;
  state.masterSummary = masterSummary;
  state.bankFacts = bankFacts;
  const loadProbe = (k) => fetch(`data/probes/${k}.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  Promise.all(["dmarc", "spf", "dkim", "mail"].map(loadProbe)).then(([dmarc, spf, dkim, mail]) => {
    state.probes = {
      dmarc: dmarc && dmarc.results || null, spf: spf && spf.results || null,
      dkim: dkim && dkim.results || null, mail: mail && mail.results || null,
    };
  });
  for (const h of hosts) {
    if (!state.byBank.has(h.a)) state.byBank.set(h.a, []);
    state.byBank.get(h.a).push(h);
  }
  state._urlReady = false;
  const u = parseBankRegistryUrl();
  applyUrlState(u);
  renderHero();
  renderOverview();
  syncControls();
  renderCensus();
  renderTimeline();
  renderDeaths();
  renderTrivia();
  renderReports();
  renderEmail();
  renderChanges();
  renderStates();
  renderAbout();
  wire();
  wirePermalinks();
  state._urlReady = true;
  switchTab(u.tab, false);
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

/* ---------- Overview: persona-led dashboard ---------- */
const PERSONAS = [
  {
    id: "customer",
    k: "Bank customer",
    h: "Check your bank",
    d: "Plain-language results for your bank's .bank.in domains — email spoofing, DNSSEC, HTTPS, test portals, exposed files — plus its recorded cyber incidents.",
    cta: "Find your bank →",
    primary: ["?tab=bank", "Find your bank →"],
    links: [
      ["bank/incidents/timeline.html", "Cyber incidents timeline →"],
      ["?tab=about", "How the audit works →"],
    ],
  },
  {
    id: "journalist",
    k: "Journalist · researcher",
    h: "Incident record & evidence",
    d: "Every recorded cyber incident against Indian banks, newest first with claim status and primary source, alongside the daily census and change feed.",
    cta: "Open timeline →",
    primary: ["bank/incidents/timeline.html", "Open incidents timeline →"],
    links: [
      ["bank/incidents/", "Incidents by bank →"],
      ["?tab=census", "Census explorer →"],
      ["?tab=changes", "Daily changes →"],
      ["?tab=reports", "Security checks →"],
    ],
  },
  {
    id: "policymaker",
    k: "Policymaker · regulator",
    h: "Rules vs what the data shows",
    d: "Each registry signal mapped to the RBI / CERT-In obligation it bears on, with monthly reports, state coverage and the active-bank master register.",
    cta: "Read the rules map →",
    primary: ["regulatory.html", "RBI rules map →"],
    links: [
      ["monthly/", "Monthly reports →"],
      ["?tab=master", "Active-bank master →"],
      ["?tab=states", "State coverage →"],
      ["?tab=reports", "Hygiene scoreboard →"],
    ],
  },
  {
    id: "developer",
    k: "Data · developer",
    h: "Open data & method",
    d: "JSON and CSV datasets, the active-bank master, llms.txt for AI assistants, and the method behind every number in the registry.",
    cta: "Browse data →",
    primary: ["?tab=about", "Data & method →"],
    links: [
      ["llms.txt", "llms.txt →"],
      ["data/exports/banks.csv", "Banks CSV →"],
      ["data/exports/hosts.csv", "Hosts CSV →"],
      ["sitemap.xml", "sitemap.xml →"],
    ],
  },
];

function personaFacts(id) {
  const s = state.stats || {};
  const t = s.totals || {};
  const r = state.reports || {};
  const dm = r.dmarc || {}, hg = r.httpsgap || {}, dn = r.dnssec || {}, te = r.testestates || {};
  const ms = state.masterSummary || {};
  if (id === "customer") return [
    ["Email trust", dm.spoofable_pct != null ? `${dm.spoofable_pct}%` : "—", "of registered domains can be spoofed"],
    ["HTTPS", hg.gap != null ? fmt(hg.gap) : "—", "hosts without a working secure connection"],
    ["DNSSEC", dn.pct != null ? `${dn.pct}%` : "—", "of registered domains signed"],
    ["Test portals", te.hosts != null ? fmt(te.hosts) : "—", "public test / UAT hostnames"],
  ];
  if (id === "journalist") {
    const counts = (state.incidents && state.incidents.counts) || {};
    return [
      ["Incidents", counts.incidents != null ? fmt(counts.incidents) : "—", "in the all-time public record"],
      ["Banks affected", counts.banks != null ? fmt(counts.banks) : "—", "with a recorded incident"],
      ["Apexes", counts.apexes != null ? fmt(counts.apexes) : "—", "with a recorded incident"],
      ["Live hosts", fmt(t.alive || 0), "resolving in today's census"],
    ];
  }
  if (id === "policymaker") return [
    ["Active banks", ms.banks != null ? fmt(ms.banks) : "—", "in the master register"],
    ["With .bank.in", ms.with_apex != null ? fmt(ms.with_apex) : "—", "active banks holding an apex"],
    ["RBI-listed", ms.rbi_listed != null ? fmt(ms.rbi_listed) : "—", "scheduled / regulated banks"],
    ["Apex banks", fmt(t.banks || 0), "in the full census"],
  ];
  return [
    ["Apex banks", fmt(t.banks || 0), "rows in banks.json"],
    ["Hosts", fmt(t.hosts || 0), "rows in hosts.json"],
    ["CSV exports", "6", "banks, hosts, reports, contacts, legal, summary"],
    ["Machine maps", "2", "llms.txt + sitemap.xml"],
  ];
}

function renderPersonaPanel() {
  const host = $("#ov-persona-panel");
  if (!host) return;
  const p = PERSONAS.find((x) => x.id === state.persona) || PERSONAS[0];
  const facts = personaFacts(p.id);
  host.innerHTML = `
    <div class="ov-panel-head">
      <div>
        <p class="ov-kicker">For ${esc(p.k.toLowerCase())}</p>
        <h3>${esc(p.h)}</h3>
        <p class="ov-panel-d">${esc(p.d)}</p>
      </div>
      <a class="ov-panel-primary" href="${esc(p.primary[0])}">${esc(p.primary[1])}</a>
    </div>
    <div class="ov-panel-grid">
      ${facts.map(([l, n, sub]) => `
        <div class="ov-fact">
          <span class="ov-fact-n">${esc(n)}</span>
          <span class="ov-fact-l">${esc(l)}</span>
          <span class="ov-fact-s">${esc(sub)}</span>
        </div>`).join("")}
    </div>
    <div class="ov-panel-links">
      ${p.links.map(([href, label]) => `<a href="${esc(href)}">${esc(label)}</a>`).join("")}
    </div>`;
}

function renderOverview() {
  const s = state.stats, t = s.totals, r = state.reports || {};
  const dm = r.dmarc || {}, dn = r.dnssec || {}, te = r.testestates || {};
  const hg = r.httpsgap || {}, ex = r.exposed || {}, web = r.web || {};
  const ms = state.masterSummary || {};
  const days = (state.changes && state.changes.days) || [];
  const chg = days.length ? days[0] : null;
  const cards = [
    {
      k: "Email trust", help: "dmarc",
      q: "Can someone email me pretending to be my bank?",
      fig: dm.spoofable_pct != null ? `${dm.spoofable_pct}%` : "—",
      lbl: "of bank domains can still be spoofed",
      desc: dm.spoofable != null
        ? `${fmt(dm.spoofable)} of ${fmt(dm.total)} registered .bank.in domains publish DMARC p=none or no record at all, so a forged sender isn't blocked.`
        : "",
      tab: "email",
    },
    {
      k: "Website encryption", help: "httpsgap",
      q: "Is my bank's website encrypted?",
      fig: hg.gap != null ? fmt(hg.gap) : "—",
      lbl: "hosts don't answer HTTPS",
      desc: hg.gap != null
        ? `Of ${fmt(hg.probed)} hosts checked, ${fmt(hg.gap)} resolve in DNS without a working secure connection — across ${fmt(hg.banks || 0)} banks. ${fmt(web.cert_expired || 0)} hosts had expired certificates.`
        : "",
      tab: "reports",
    },
    {
      k: "DNS hijack protection", help: "dnssec",
      q: "Could a hijacker redirect my bank's website?",
      fig: dn.pct != null ? `${dn.pct}%` : "—",
      lbl: "of registered domains are DNSSEC-signed",
      desc: dn.registered != null
        ? `${fmt(dn.unsigned_banks != null ? dn.unsigned_banks : dn.registered - dn.signed)} of ${fmt(dn.registered)} bank domains leave their DNS answers unsigned — a network attacker could send visitors to a look-alike site.`
        : "",
      tab: "reports",
    },
    {
      k: "Test portals", help: "testestates",
      q: "Are banks' test logins visible on the internet?",
      fig: te.hosts != null ? fmt(te.hosts) : "—",
      lbl: "test / UAT hostnames are public",
      desc: te.hosts != null
        ? `Staging and pre-production hosts resolving publicly across ${fmt(te.banks)} banks — often older code with weaker security.`
        : "",
      tab: "reports",
    },
    {
      k: "Exposed files", help: "exposed",
      q: "Are internal files readable on bank websites?",
      fig: ex.hosts_with_any != null ? fmt(ex.hosts_with_any) : "—",
      lbl: "hosts exposed config or backup files",
      desc: ex.hosts_probed
        ? `Of ${fmt(ex.hosts_probed)} hosts checked, ${fmt(ex.hosts_with_any)} served a file like .env or .git/config that should never be public. Contents are never stored.`
        : "",
      tab: "reports",
    },
    {
      k: "Domain life", help: "lifecycle",
      q: "Are banks' .bank.in domains alive and maintained?",
      fig: fmt(t.alive),
      lbl: "hosts alive today",
      desc: `${fmt(t.dead)} confirmed dead and ${fmt(t.silent)} silent out of ${fmt(t.hosts)} hosts across ${fmt(t.banks)} .bank.in bank domains.`,
      tab: "deaths",
    },
  ];
  const rulesCard = {
    k: "RBI's .bank.in mandate", help: null,
    q: "Does my bank follow RBI's .bank.in rules?",
    fig: ms.with_apex != null ? fmt(ms.with_apex) : "—",
    lbl: "active banks hold a .bank.in domain",
    desc: ms.banks
      ? `Of ${fmt(ms.banks)} active Indian banks in our master register (${fmt(ms.rbi_listed || 0)} RBI-listed), ${fmt(ms.banks - (ms.with_apex || 0))} have no .bank.in domain yet. RBI's April 2025 circular requires banks to move to .bank.in.`
      : "",
    href: "regulatory.html",
  };
  const cardHtml = (c) => `
    <article class="ov-card">
      <div class="ov-card-top"><span class="ov-kicker">${esc(c.k)}</span>${c.help ? qh(c.help) : ""}</div>
      <h3>${esc(c.q)}</h3>
      <p class="ov-fig"><span class="ov-num">${c.fig}</span><span class="ov-lbl">${esc(c.lbl)}</span></p>
      <p class="ov-desc">${esc(c.desc)}</p>
      ${c.href ? `<a class="ov-go" href="${esc(c.href)}">See the rules →</a>` : `<button type="button" class="ov-go" data-goto="${esc(c.tab)}">See the details →</button>`}
    </article>`;
  const changeLine = chg
    ? `<p class="ov-change">Latest refresh <b>${esc(chg.date)}</b>: ${fmt(chg.new_hosts_n || 0)} new hosts · ${fmt(chg.deaths_n || 0)} deaths · ${fmt(chg.revived_n || 0)} revived · ${fmt(chg.new_banks_n || 0)} new banks — <button type="button" class="linklike" data-goto="changes">see changes</button></p>`
    : `<p class="card-sub">No daily change record yet.</p>`;
  const quick = [
    ["census", "Census explorer"], ["master", "Active banks"], ["timeline", "Timeline"],
    ["deaths", "Death registry"], ["states", "States"], ["trivia", "Trivia"], ["about", "About & method"],
  ];
  $("#panel-overview").innerHTML = `
    <div class="card ov-hero">
      <p class="ov-kicker">CashlessConsumer · continuous public audit · snapshot ${esc(s.snapshot)}</p>
      <h2>Start with your bank</h2>
      <p class="card-sub">Type your bank's name, IFSC code or <code>.bank.in</code> domain to see what our daily public audit finds — its websites, email protection, DNS and exposed surfaces.</p>
      <form class="ov-search" id="ov-search-form" role="search">
        <label class="sr-only" for="ov-search">Find your bank</label>
        <input id="ov-search" type="search" autocomplete="off" spellcheck="false" placeholder="Bank name, IFSC code or domain…">
        <button type="submit">Check your bank →</button>
      </form>
      <div class="ov-try"><span>Try:</span>${["SBI", "HDFC", "ICICI", "Axis", "Kotak", "Bank of Baroda"].map((x) => `<button type="button" class="chip" data-ovq="${esc(x)}">${esc(x)}</button>`).join("")}</div>
      <div class="ov-hero-links">
        <a class="ov-hero-link primary" href="bank/incidents/timeline.html">Cyber incidents timeline →</a>
        <a class="ov-hero-link" href="regulatory.html">RBI rules map →</a>
        <a class="ov-hero-link" href="?tab=about">How this audit works →</a>
      </div>
    </div>

    <section class="ov-personas" aria-label="Start by who you are">
      <div class="ov-personas-head">
        <p class="ov-kicker">Start by who you are</p>
        <h2>Choose your path</h2>
      </div>
      <div class="ov-persona-tabs" role="group" aria-label="Browsing persona">
        ${PERSONAS.map((p) => `
          <button type="button" class="ov-persona${p.id === state.persona ? " on" : ""}" data-persona="${p.id}" aria-pressed="${p.id === state.persona}">
            <span class="ov-persona-k">${esc(p.k)}</span>
            <span class="ov-persona-h">${esc(p.h)}</span>
            <span class="ov-persona-d">${esc(p.d)}</span>
            <span class="ov-persona-go">${esc(p.cta)}</span>
          </button>`).join("")}
      </div>
      <div id="ov-persona-panel" class="ov-persona-panel" aria-live="polite"></div>
    </section>

    <div class="ov-sec-head">
      <h2>Today's audit at a glance</h2>
      <p>Seven <b>objective</b> questions a bank customer can ask. Tap the <span class="qhelp qstatic" aria-hidden="true">?</span> on any check for a plain-language explanation, or drill into the evidence.</p>
    </div>
    <div class="ov-grid">
      ${cards.map(cardHtml).join("")}
      ${cardHtml(rulesCard)}
    </div>

    <div class="card ov-more">
      <h3>What changed latest</h3>
      ${changeLine}
      <div class="ov-quicklinks">
        <span>Drill into the detailed records:</span>
        ${quick.map(([tt, l]) => `<button type="button" class="chip" data-goto="${tt}">${esc(l)}</button>`).join("")}
      </div>
      <p class="card-sub" style="margin-top:10px">New here? Read <a href="?tab=about">how this works and why</a>, or the <a href="regulatory.html">RBI rules map</a>.</p>
    </div>

    <section class="card ov-latest" id="ov-latest" aria-live="polite"></section>`;
  const p = $("#panel-overview");
  renderOverviewLatest();
  renderPersonaPanel();
  loadIncidents();
  p.querySelectorAll("[data-persona]").forEach((b) => b.addEventListener("click", () => {
    const id = b.dataset.persona;
    if (!PERSONAS.some((x) => x.id === id)) return;
    state.persona = id;
    try { localStorage.setItem("bankregistry.persona", id); } catch (e) {}
    p.querySelectorAll("[data-persona]").forEach((x) => {
      const on = x.dataset.persona === id;
      x.classList.toggle("on", on);
      x.setAttribute("aria-pressed", String(on));
    });
    renderPersonaPanel();
  }));
  p.querySelectorAll("[data-goto]").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.goto)));
  const form = $("#ov-search-form");
  if (form) form.addEventListener("submit", (e) => {
    e.preventDefault();
    const v = $("#ov-search").value.trim();
    if (!v) return;
    state.bankQ = v; state.bankSel = null;
    switchTab("bank");
  });
  p.querySelectorAll("[data-ovq]").forEach((b) => b.addEventListener("click", () => {
    state.bankQ = b.dataset.ovq; state.bankSel = null;
    switchTab("bank");
  }));
}

/* ---------- Tabs ---------- */
function switchTab(name, push = true) {
  if (!document.getElementById(`panel-${name}`)) return;
  state.tab = name;
  document.querySelectorAll(".tabs [data-tab]").forEach((b) => {
    const on = b.dataset.tab === name;
    b.classList.toggle("on", on);
    if (on) {
      b.setAttribute("aria-current", "true");
      const nav = b.closest(".tabs");
      if (nav && nav.scrollWidth > nav.clientWidth + 2) {
        const nr = nav.getBoundingClientRect(), br = b.getBoundingClientRect();
        const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        nav.scrollBy({ left: (br.left - nr.left) - (nav.clientWidth - br.width) / 2, behavior: reduce ? "auto" : "smooth" });
      }
    } else b.removeAttribute("aria-current");
  });
  document.querySelectorAll(".tab-panel").forEach((p) => { p.hidden = p.id !== `panel-${name}`; });
  const strip = $("#stats-strip");
  if (strip) strip.hidden = name !== "overview";
  if (name === "master") loadMaster();
  if (name === "bank") { loadLookup(); loadIncidents(); }
  syncUrl(push);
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

  $("#results-meta").innerHTML = `Showing <b>${fmt(rows.length)}</b> ${isBanks ? "banks" : "hosts"}${state.q ? ` matching “<b>${esc(state.q)}</b>”` : ""}${state.status !== "all" ? ` · filter: <b>${state.status}</b>` : ""} · <button type="button" class="linklike" data-copyurl="1" title="Copy a shareable link to this view">🔗 Copy link</button>`;

  const wrap = $("#table-wrap");
  if (isBanks) {
    wrap.innerHTML = `
      <table>
        <thead><tr>
          <th>Bank</th><th>Born</th><th class="num">Hosts</th><th>Life</th>
          <th>DNSSEC ${qh("dnssec")}</th><th>Registrant</th><th>First seen</th>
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
  syncUrl(false);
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
    <div class="dh"><a class="kundli-link" href="?tab=bank&amp;apex=${encodeURIComponent(b.d)}">Bank Kundli →</a> · ${fmt(b.h)} hosts · ${b.a} alive · ${b.s} silent · ${b.dl} dead · created ${esc(b.created || "unknown")} · delegated ${b.del ? "yes" : "no"} · nameservers ${b.inz ? "in-zone" : "external/unknown"}</div>
    ${b.ic ? `<div class="dh ifsc-line">IFSC bank code <b class="mono">${esc(b.ic)}</b> · ${esc(b.ifn || "")}${b.ift ? " · " + esc(b.ift) : ""} · ${fmt(b.ifb)} branches · sample <span class="mono">${esc(b.ifs || "")}</span></div>` : ""}
    ${probeBadges(b.d)}
    <div class="host-chips">${chips}${more > 0 ? `<span class="hchip">… ${fmt(more)} more (search to narrow)</span>` : ""}</div>
  </div></td></tr>`;
}

/* ---------- SVG bar charts ---------- */
function barChart(data, { color = "var(--teal)", labelEvery = 2, height = 190, valueKey = "n", labelKey = "m", label = "Bar chart" } = {}) {
  const W = 640, H = height, padL = 34, padR = 8, padT = 16, padB = 26;
  const iw = W - padL - padR, ih = H - padT - padB;
  const max = Math.max(...data.map((d) => d[valueKey]), 1);
  const step = iw / data.length;
  const bw = Math.max(4, step * 0.72);
  const niceMax = niceCeil(max);
  let out = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="${esc(label)}">`;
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
    out += `<rect class="bar" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="1.5" style="fill:${color}"><title>${esc(d[labelKey])}: ${fmt(v)}</title></rect>`;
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

function hbars(items, color = "var(--teal)") {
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
      <div class="chart">${barChart(births, { color: "var(--ok)", labelEvery: 2, label: "New .bank.in apex registrations per month (WHOIS created dates)" })}</div>
    </div>
    <div class="card">
      <h2>Our census first sighting — <span style="color:var(--navy)">discovery dates</span></h2>
      <p class="card-sub">When a host first appeared in the bank-in-domains probe ledger (daily git, Jun → Dec 2026). The June baseline holds everything known at census start; the August spike is the CT-log expansion. Peak: <b>${esc(peakDisc.m)}</b> with <b>${fmt(peakDisc.n)}</b> first-sightings. <i>Caveat: the ledger freezes each row's probe result at first sighting, so this is a discovery timeline, not a liveness-over-time timeline.</i></p>
      <div class="chart">${barChart(disc, { color: "var(--teal)", labelEvery: 1, label: "Hosts first seen per month in the probe ledger" })}</div>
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
        ${hbars(state.stats.top_registrants.slice(0, 12).map((r) => [r.name, r.n]), "var(--ok)")}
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
      <h2>DNSSEC gap ${qh("dnssec")} <span class="count-pill">${d.pct}% signed</span></h2>
      <p class="card-sub">DNSSEC lets a resolver verify that a bank's DNS answer was not tampered with — without it, DNS spoofing can redirect customers to a look-alike site. ${fmt(d.signed)} of ${fmt(d.registered)} registered apexes sign their zone; ${fmt(d.unsigned_banks)} do not. Coverage by institution type:</p>
      <div class="rbars">${bars}</div>
      <h3 class="rsub-h">Largest unsigned estates</h3>
      <div class="table-wrap" style="max-height:250px">${mini(["Bank", "Type", "Hosts"], unsRows)}</div>
    </div>

    <div class="card">
      <h2>Public test estates ${qh("testestates")} <span class="count-pill">${fmt(te.hosts)} hosts · ${te.banks} banks</span></h2>
      <p class="card-sub">Alive hosts whose name carries a test/UAT/dev token — staging portals, test APIs and pre-production apps resolving in public DNS. Test environments typically run older code with weaker controls; they are a routine target for attackers and a gap RBI/CERT-In guidance tells banks to keep segregated from production. Counted here: DNS-resolving hosts with a label containing “uat” or a label token in test/testing/stage/staging/qa/sit/dev/demo/sandbox/sbx/preprod.</p>
      <div class="table-wrap" style="max-height:250px">${mini(["Bank", "Test hosts"], cntRows(te.top))}</div>
    </div>

    <div class="card">
      <h2>HTTPS gap ${qh("httpsgap")} <span class="count-pill">${fmt(hg.gap)} of ${fmt(hg.probed)} probed</span></h2>
      <p class="card-sub">Hosts our probe ledger saw resolving in DNS where an HTTPS request did not succeed — plaintext HTTP or a broken certificate. ${hg.banks} banks affected. Browsers warn before loading these, but any form or login sent over the wire travels unencrypted.</p>
      <div class="table-wrap" style="max-height:250px">${mini(["Bank", "No-HTTPS hosts"], cntRows(hg.top))}</div>
    </div>

    <div class="card">
      <h2>Default hosting hostnames ${qh("hosting")} <span class="count-pill">${fmt(ho.hosts)} hosts · ${ho.banks} banks</span></h2>
      <p class="card-sub">Alive hosts left on stock hosting and mail-detection names — cPanel, webmail, autodiscover and friends. Each is a default install surface: unpatched control panels are continuously scanned and attacked. Breakdown by prefix:</p>
      <div class="host-chips" style="margin-bottom:12px">${prefixChips}</div>
      <div class="table-wrap" style="max-height:250px">${mini(["Bank", "Default hosts"], cntRows(ho.top))}</div>
    </div>

    <div class="card">
      <h2>Hygiene scoreboard ${qh("scoreboard")} <span class="count-pill">worst ${r.scoreboard.length} banks</span></h2>
      <p class="card-sub">Banks carrying the most independent hygiene warnings at once — no DNSSEC, public test hosts, no-HTTPS hosts, default hostnames.</p>
      <div class="table-wrap" style="max-height:520px">
        <table><thead><tr><th>Bank</th><th>Type</th><th>Hosts</th><th>Signals</th></tr></thead>
        <tbody>${scoreRows}</tbody></table>
      </div>
    </div>

    ${extraReportCards(r)}
    <p class="rnote">Reports regenerate on every refresh (${esc(r.date || state.stats.snapshot)}). Method: ${esc(r.method.testestates || "")}</p>`;
}

function rTable(head, rows) {
  if (!rows) return "";
  return `<div class="table-wrap" style="max-height:300px"><table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
}

function rBarRows(rows) {
  return `<div class="rbars">${rows.map((x) => `
    <div class="rbar"><span class="rlab">${esc(x.label)}</span>
      <span class="rtrack"><span class="rfill" style="width:${Math.max(2, Number(x.pct) || 0)}%"></span></span>
      <span class="rval">${esc(x.val)}</span></div>`).join("")}</div>`;
}

function extraReportCards(r) {
  let out = "";
  const dp = r.dnssec_probe, caa = r.caa, ip6 = r.ipv6, nsp = r.ns, cn = r.cname;
  if (dp || caa || ip6 || nsp || cn) {
    const stateRows = dp ? Object.entries(dp.states).sort((a, b) => b[1] - a[1])
      .map(([k, v]) => `<tr><td class="domain">${esc(k)}</td><td class="num">${fmt(v)}</td></tr>`).join("") : "";
    const algChips = dp ? Object.entries(dp.algorithms).map(([k, v]) => `<span class="hchip"><b>${esc(k)}</b> · ${fmt(v)}</span>`).join("") : "";
    const dnsBars = dp && dp.by_type ? rBarRows(dp.by_type.filter((t) => t.n >= 3).map((t) => ({ label: t.type, pct: t.pct, val: `${t.hit}/${t.n} · ${t.pct}%` }))) : "";
    const caaBars = caa && caa.by_type ? rBarRows(caa.by_type.filter((t) => t.n >= 3).map((t) => ({ label: t.type, pct: t.pct, val: `${t.hit}/${t.n} · ${t.pct}%` }))) : "";
    const ipRows = ip6 ? Object.entries(ip6.counts).map(([k, v]) => `<tr><td class="domain">${esc(k)}</td><td class="num">${fmt(v)}</td></tr>`).join("") : "";
    const nsRows = nsp ? nsp.providers.map((x) => `<tr><td class="domain">${esc(x.provider)}</td><td class="num">${fmt(x.n)}</td></tr>`).join("") : "";
    const cnRows = cn ? (cn.risky_sample || []).map((x) => `<tr><td class="domain">${esc(x.host)}</td><td class="dim mono">${esc(x.cname || "")}</td></tr>`).join("") : "";
    out += `<div class="card">
      <h2>DNS hygiene <span class="count-pill">${dp ? dp.signed_pct + "% DNSSEC-signed" : "probe"}</span></h2>
      <p class="card-sub">Direct DNS queries across every registered apex: DNSSEC chain state (DS + DNSKEY match, RRSIG), CAA record adoption, IPv6 readiness, nameserver diversity and dangling CNAMEs across alive hosts. A broken DNSSEC chain fails closed; a dangling CNAME is a subdomain takeover risk.</p>
      ${dp ? `<h3 class="rsub-h">DNSSEC chain ${qh("dnssec_chain")} (${fmt(dp.signed)} of ${fmt(dp.total)} signed)</h3>
        <div class="host-chips" style="margin-bottom:10px">${algChips}</div>
        ${dnsBars}
        ${rTable(["Chain state", "Apexes"], stateRows)}` : ""}
      ${caa ? `<h3 class="rsub-h">CAA records ${qh("caa")} — ${fmt(caa.present)} of ${fmt(caa.total)} (${caa.pct}%)</h3>${caaBars}` : ""}
      ${ip6 ? `<h3 class="rsub-h">IPv6 readiness ${qh("ipv6")} — ${ip6.any_pct}% have AAAA (${ip6.pct_both}% apex+www)</h3>${rTable(["Coverage", "Apexes"], ipRows)}` : ""}
      ${nsp ? `<h3 class="rsub-h">Nameserver spread ${qh("ns")} — median ${nsp.median} NS per apex, ${fmt(nsp.one_or_zero)} with ≤1</h3>${rTable(["DNS provider", "Apexes"], nsRows)}` : ""}
      ${cn ? `<h3 class="rsub-h">Dangling CNAMEs ${qh("cname")} — ${fmt(cn.dangling)} of ${fmt(cn.cnames)} CNAMEs (${fmt(cn.takeover_risk)} takeover-prone)</h3>${cnRows ? rTable(["Host", "CNAME target"], cnRows) : ""}` : ""}
    </div>`;
  }
  const w = r.web;
  if (w) {
    const gradeRows = Object.entries(w.grades).sort((a, b) => b[1] - a[1]).map(([k, v]) => `<tr><td class="domain">${esc(k)}</td><td class="num">${fmt(v)}</td></tr>`).join("");
    const srvRows = w.servers.map((x) => `<tr><td class="domain">${esc(x.name)}</td><td class="num">${fmt(x.n)}</td></tr>`).join("");
    const cdnRows = w.cdn.map((x) => `<tr><td class="domain">${esc(x.name)}</td><td class="num">${fmt(x.n)}</td></tr>`).join("");
    const trkRows = w.trackers.map((x) => `<tr><td class="domain">${esc(x.host)}</td><td class="num">${fmt(x.n)}</td></tr>`).join("");
    const weakRows = w.weak_hosts_top.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="num">${fmt(x.n)}</td></tr>`).join("");
    const missHsts = w.missing_hsts_top.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="num">${fmt(x.n)}</td></tr>`).join("");
    const cookiePct = w.cookies ? Math.round(100 * w.cookies_unflagged / w.cookies) : 0;
    out += `<div class="card">
      <h2>Web &amp; TLS hygiene ${qh("header_grade")} <span class="count-pill">${fmt(w.responded)} of ${fmt(w.hosts)} hosts answered</span></h2>
      <p class="card-sub">One HTTPS GET plus TLS handshakes per alive host — read-only. Header grade from HSTS, CSP, X-Frame-Options, X-Content-Type-Options, Referrer-Policy and Permissions-Policy; certificate expiry and chain validity verified against the hostname; TLS 1.0/1.1 support flagged; cookies checked for Secure/HttpOnly/SameSite; third-party script hosts inventoried from the HTML head.</p>
      <div class="rbars">${rBarRows(Object.entries(w.grades).sort((a, b) => b[0].localeCompare(a[0])).map(([g, n]) => ({ label: `header grade ${g}`, pct: Math.round(100 * n / Math.max(1, w.responded)), val: fmt(n) })))}</div>
      <h3 class="rsub-h">HSTS ${qh("hsts")} — ${fmt(w.hsts)} hosts set it, ${fmt(w.hsts_preload)} preload-ready</h3>
      ${rTable(["Bank", "Hosts missing HSTS"], missHsts)}
      <h3 class="rsub-h">Certificates ${qh("certs")} — ${fmt(w.cert_expired)} expired · ${fmt(w.cert_within_14d)} ≤14d · ${fmt(w.cert_within_30d)} ≤30d · ${fmt(w.chain_invalid)} invalid chain · ${fmt(w.san_mismatch)} SAN mismatch</h3>
      ${rTable(["Server", "Hosts"], srvRows)}
      ${cdnRows ? `<h3 class="rsub-h">CDN / WAF fingerprint</h3>${rTable(["Fingerprint", "Hosts"], cdnRows)}` : ""}
      <h3 class="rsub-h">Cookies &amp; trackers ${qh("cookies")}${qh("trackers")} — ${fmt(w.cookies)} cookies, ${fmt(w.cookies_unflagged)} (${cookiePct}%) missing a flag</h3>
      ${trkRows ? rTable(["Third-party script/tracker host", "Hosts"], trkRows) : ""}
      ${weakRows ? `<h3 class="rsub-h">Weak header-grade hosts by bank</h3>${rTable(["Bank", "Low-grade hosts"], weakRows)}` : ""}
    </div>`;
  }
  if (r.exposed) {
    const ex = r.exposed;
    const c = ex.counts || {};
    const sig = (o) => Object.entries(o || {}).map(([k, v]) => `<span class="sigchip">${esc(k)} · ${fmt(v)}</span>`).join(" ");
    const exRows = (ex.by_bank || []).map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="dim">${esc(x.t || "—")}</td><td class="num">${fmt(x.h)}</td><td>${sig(x.signals)}</td></tr>`).join("");
    out += `<div class="card">
      <h2>Exposed files ${qh("exposed")} <span class="count-pill">${fmt(ex.hosts_with_any || 0)} of ${fmt(ex.hosts_probed || 0)} hosts show a leak</span></h2>
      <p class="card-sub">Read-only GET checks for well-known exposed files (<code>/.git/config</code>, <code>/.env</code>, <code>/phpinfo.php</code>, <code>/server-status</code>) across alive hosts. A hit means HTTP 200 and the body matches the file's expected shape; contents are never stored. <code>/admin</code> presence is counted as an informational status (200/401/403), not an exposure.</p>
      <div class="host-chips" style="margin-bottom:10px">
        <span class="hchip"><b>.git</b> · ${fmt(c.git || 0)}</span>
        <span class="hchip"><b>.env</b> · ${fmt(c.env || 0)}</span>
        <span class="hchip"><b>phpinfo</b> · ${fmt(c.phpinfo || 0)}</span>
        <span class="hchip"><b>server-status</b> · ${fmt(c.server_status || 0)}</span>
        <span class="hchip"><b>admin present</b> · ${fmt(ex.admin_present || 0)}</span>
      </div>
      ${exRows ? rTable(["Bank", "Type", "Hosts", "Exposures"], exRows) : `<p class="card-sub">No exposed files found on the probed estate.</p>`}
    </div>`;
  }
  const cmp = r.comparison;
  if (cmp && cmp.length) {
    const rows = cmp.map((t) => `<tr><td class="domain">${esc(t.type)}</td><td class="num">${fmt(t.n)}</td><td class="num">${t.dnssec}%</td><td class="num">${t.dmarc_reject}%</td><td class="num">${t.spf_strict}%</td><td class="num">${t.mta_sts}%</td><td class="num">${t.caa}%</td><td class="num">${t.ipv6}%</td><td class="num">${t.hsts}%</td></tr>`).join("");
    const fRows = r.hall_of_fame.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="dim">${esc(x.t || "—")}</td><td class="num">${fmt(x.h)}</td></tr>`).join("");
    const sRows = r.hall_of_shame.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="dim">${esc(x.t || "—")}</td><td class="num">${fmt(x.h)}</td><td>${x.signals.map((sg) => `<span class="sigchip">${esc(sg)}</span>`).join(" ")}</td></tr>`).join("");
    out += `<div class="card">
      <h2>Bank-type comparison <span class="count-pill">${fmt(r.clean_count)} of ${fmt(r.scored_count)} banks with no warning</span></h2>
      <p class="card-sub">Hygiene percentage by institution type (IFSC directory type, else unmapped): DNSSEC-signed, DMARC p=reject, SPF -all, MTA-STS, CAA present, IPv6, HSTS on hosts.</p>
      ${rTable(["Type", "Banks", "DNSSEC", "DMARC", "SPF", "MTA-STS", "CAA", "IPv6", "HSTS"], rows)}
      <h3 class="rsub-h">Hall of fame — cleanest estates</h3>
      ${rTable(["Bank", "Type", "Hosts"], fRows)}
      <h3 class="rsub-h">Hall of shame — most simultaneous warnings</h3>
      ${rTable(["Bank", "Type", "Hosts", "Signals"], sRows)}
    </div>`;
  }
  return out;
}

/* ---------- Email trust ---------- */
function probeBadges(apex) {
  const P = state.probes;
  if (!P) return "";
  const out = [];
  if (P.dmarc && P.dmarc[apex]) {
    const d = P.dmarc[apex];
    out.push(`<span class="sigchip">DMARC ${esc(d.policy || "missing")}</span>`);
  }
  if (P.spf && P.spf[apex]) {
    const q = P.spf[apex].qualifier;
    out.push(`<span class="sigchip">SPF ${esc(q ? q + "all" : "missing")}</span>`);
  }
  if (P.dkim && P.dkim[apex]) {
    const n = (P.dkim[apex].selectors || []).length;
    if (n) out.push(`<span class="sigchip">DKIM ${n} selector${n > 1 ? "s" : ""}</span>`);
  }
  if (P.mail && P.mail[apex]) {
    const m = P.mail[apex];
    if (m.mta_sts) out.push(`<span class="sigchip">MTA-STS ${esc(m.mta_sts_mode || "")}</span>`);
  }
  return out.length ? `<div class="dh">${out.join(" ")}</div>` : "";
}

function renderEmail() {
  const r = state.reports;
  const d = r && r.dmarc, s = r && r.spf, k = r && r.dkim, m = r && r.mail, dormant = r && r.dormant;
  if (!d && !s && !k && !m) {
    const el = $("#panel-email");
    if (el) el.innerHTML = `<div class="card"><h2>Email trust</h2><p class="card-sub">Probe data not yet collected. Run <code>scripts/bankprobe.py probe dmarc|spf|dkim|mail</code> and rebuild reports.</p></div>`;
    return;
  }
  const bars = (rows) => rBarRows(rows.filter((t) => t.n >= 3).map((t) => ({ label: t.type, pct: t.pct, val: `${t.hit}/${t.n} · ${t.pct}%` })));
  const dm = d ? `
    <div class="card">
      <h2>Can someone spoof this bank? ${qh("dmarc")} <span class="count-pill">${d.enforced_pct}% at p=reject</span></h2>
      <p class="card-sub">DMARC tells receiving mail servers what to do when a message claiming to be from the bank fails SPF/DKIM. <code>p=none</code> or no record means the envelope From can be forged in transit. Of ${fmt(d.total)} registered apexes, ${fmt(d.spoofable)} (${d.spoofable_pct}%) are spoofable today: ${fmt(d.policies.none)} publish p=none and ${fmt(d.policies.missing)} have no record. ${fmt(d.policies.quarantine)} quarantine and ${fmt(d.policies.reject)} reject.</p>
      ${bars(d.by_type)}
      <h3 class="rsub-h">Largest spoofable estates</h3>
      ${rTable(["Bank", "Type", "Hosts", "DMARC"], d.spoofable_top.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="dim">${esc(x.t || "—")}</td><td class="num">${fmt(x.h)}</td><td>${esc(x.policy)}</td></tr>`).join(""))}
    </div>` : "";
  const sp = s ? `
    <div class="card">
      <h2>SPF strictness ${qh("spf")} <span class="count-pill">${fmt(s.strict)} of ${fmt(s.total)} end in -all</span></h2>
      <p class="card-sub">SPF lists which servers may send mail for a domain. The terminal qualifier decides what happens to everything else: <code>-all</code> is strict, <code>~all</code> softfails (often delivered), missing or <code>+all</code> is wide open. ${fmt(s.weak)} apexes are weak: ${fmt(s.qualifiers.tilde_all)} ~all, ${fmt(s.qualifiers.no_all)} with no all, ${fmt(s.qualifiers.missing)} with no SPF record. ${fmt(s.over10)} exceed 10 DNS lookups.</p>
      ${bars(s.by_type)}
      <h3 class="rsub-h">Weakest SPF by estate size</h3>
      ${rTable(["Bank", "Type", "Hosts", "SPF"], s.weak_top.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="dim">${esc(x.t || "—")}</td><td class="num">${fmt(x.h)}</td><td>${esc(x.spf)}</td></tr>`).join(""))}
    </div>` : "";
  const dk = k ? `
    <div class="card">
      <h2>DKIM selector discovery ${qh("dkim")} <span class="count-pill">${fmt(k.apexes_with_selector)} apexes show a selector</span></h2>
      <p class="card-sub">Probed ${Object.keys(k.by_selector).length} common selectors (<code>${Object.keys(k.by_selector).slice(0, 6).map(esc).join(", ")}</code>…). A found selector means the zone publishes a DKIM key — a lower bound, since absence is not proof no DKIM is used.</p>
      ${bars(k.by_type)}
      ${rTable(["Selector", "Apexes"], Object.entries(k.by_selector).map(([sel, n]) => `<tr><td class="domain mono">${esc(sel)}</td><td class="num">${fmt(n)}</td></tr>`).join(""))}
    </div>` : "";
  const ml = m ? `
    <div class="card">
      <h2>Mail transport security ${qh("mta_sts")}${qh("tls_rpt")}${qh("dane")}${qh("bimi")} <span class="count-pill">${fmt(m.mta_sts)} MTA-STS · ${fmt(m.tls_rpt)} TLS-RPT</span></h2>
      <p class="card-sub">MTA-STS and DANE pin a domain's mail transport, TLS-RPT reports failures, and BIMI displays the bank's logo in supporting inboxes. Of ${fmt(m.total)} apexes, ${fmt(m.with_mx)} publish MX records and ${fmt(m.no_mx)} do not; MTA-STS is set on ${fmt(m.mta_sts)} (${fmt(m.mta_sts_enforce)} enforce, ${fmt(m.mta_sts_testing)} testing), TLS-RPT on ${fmt(m.tls_rpt)}, DANE on ${fmt(m.dane)}, BIMI on ${fmt(m.bimi)}.</p>
      ${bars(m.by_type)}
    </div>` : "";
  const dr = dormant ? `
    <div class="card">
      <h2>Dormant apex lockdown ${qh("dormant")} <span class="count-pill">${fmt(dormant.spoofable)} of ${fmt(dormant.with_hosts)} spoofable</span></h2>
      <p class="card-sub">Apexes with hosts but no MX records do not send mail — they should still be locked with <code>_dmarc p=reject</code> and <code>v=spf1 -all</code> so nobody can spoof them. Of ${fmt(dormant.with_hosts)} dormant apexes with hosts, ${fmt(dormant.locked)} are locked and ${fmt(dormant.spoofable)} are not.</p>
      ${rTable(["Bank", "Type", "Hosts", "DMARC", "SPF"], dormant.spoofable_top.map((x) => `<tr><td class="domain">${esc(x.d)}</td><td class="dim">${esc(x.t || "—")}</td><td class="num">${fmt(x.h)}</td><td>${esc(x.dmarc)}</td><td>${esc(x.spf)}</td></tr>`).join(""))}
    </div>` : "";
  $("#panel-email").innerHTML = dm + sp + dk + ml + dr;
}

/* ---------- Changes tab ---------- */
function renderChanges() {
  const c = state.changes;
  const al = state.alerts;
  const el = $("#panel-changes");
  if (!c || !c.days || !c.days.length) {
    el.innerHTML = `<div class="card"><h2>Changes</h2><p class="card-sub">Daily change feed not yet generated. Run <code>scripts/changes.py</code> and rebuild.</p></div>`;
    return;
  }
  const days = c.days.slice();
  const total = (k) => days.reduce((n, d) => n + (d[k] || 0), 0);
  const idx = {};
  for (const a of (al && al.items) || []) {
    (idx[a.d] = idx[a.d] || []).push(a);
  }
  const dayHtml = days.map((d) => {
    const events = [];
    for (const h of d.new_hosts || []) events.push(`<li><span class="chg-tag new">new host</span> <span class="mono">${esc(h.a)}</span> → <span class="mono">${esc(h.d)}</span>${(idx[h.d] || []).map((a) => ` <span class="chg-tag ${a.severity === "high" ? "alert" : "warn"}" title="${esc(a.detail)}">${esc(a.kind)}</span>`).join("")}</li>`);
    for (const b of d.new_banks || []) events.push(`<li><span class="chg-tag new">new bank</span> <span class="mono">${esc(typeof b === "string" ? b : b.d)}</span>${(idx[typeof b === "string" ? b : b.d] || []).map((a) => ` <span class="chg-tag warn" title="${esc(a.detail)}">${esc(a.kind)}</span>`).join("")}</li>`);
    for (const h of d.deaths || []) events.push(`<li><span class="chg-tag dead">death</span> <span class="mono">${esc(h.a)}</span> → <span class="mono">${esc(h.d)}</span> <span class="dim">(was ${esc(h.was || "alive")})</span></li>`);
    for (const h of d.revived || []) events.push(`<li><span class="chg-tag rev">revived</span> <span class="mono">${esc(h.a)}</span> → <span class="mono">${esc(h.d)}</span> <span class="dim">(now ${esc(h.now || "alive")})</span></li>`);
    for (const x of d.grade_drops || []) events.push(`<li><span class="chg-tag warn">grade drop</span> <span class="mono">${esc(x.d)}</span> <span class="dim">${esc(x.from || x.was || "")} → ${esc(x.to || x.now || "")}</span></li>`);
    const exp = d.cert_expiring_30d_n ? `<li><span class="chg-tag warn">certs</span> ${fmt(d.cert_expiring_30d_n)} certs expiring within 30 days${(d.cert_expiring || []).length ? ` — soonest: <span class="mono">${esc(d.cert_expiring[0].d)}</span> (${esc(d.cert_expiring[0].days)}d)` : ""}</li>` : "";
    if (!events.length && !exp) events.push(`<li class="dim">No changes recorded.</li>`);
    return `<div class="card chg-day">
      <h3>${esc(d.date)} <span class="count-pill">${fmt((d.new_hosts_n || 0) + (d.deaths_n || 0) + (d.revived_n || 0) + (d.new_banks_n || 0))} changes</span></h3>
      <ul class="chg-list">${events.join("")}${exp}</ul>
    </div>`;
  }).join("");

  const alertsHtml = (al && al.items && al.items.length) ? `
    <div class="card">
      <h2>Alerts <span class="count-pill">${fmt(al.items.length)} open signals</span></h2>
      <p class="card-sub">Automated flags from <code>scripts/alerts.py</code>: exposed admin/config paths and soon-expiring certificates detected by today's read-only probes. These are signals, not confirmed vulnerabilities.</p>
      <div class="table-wrap" style="max-height:360px">
        <table>
          <thead><tr><th>Bank</th><th>Host</th><th>Signal</th><th>Detail</th></tr></thead>
          <tbody>${al.items.slice(0, 120).map((a) => `<tr>
            <td class="domain"><a class="kundli-link" href="?tab=bank&amp;apex=${encodeURIComponent(a.a)}">${esc(a.a)}</a></td>
            <td class="domain mono" style="font-size:12px">${esc(a.d)}</td>
            <td><span class="chg-tag ${a.severity === "high" ? "alert" : "warn"}">${esc(a.kind)}</span></td>
            <td class="dim">${esc(a.detail)}</td>
          </tr>`).join("")}</tbody>
        </table>
      </div>
    </div>` : "";

  el.innerHTML = `
    <div class="defs">
      <div class="def alive"><span class="dot"></span><span><b>Daily change feed</b> — today's registry diffed against the last committed snapshot, rolling ${fmt(days.length)} day${days.length > 1 ? "s" : ""}.</span></div>
    </div>
    <div class="trio-cards">
      <div class="card stat-card"><span class="num">${fmt(total("new_hosts_n"))}</span><span class="lbl">new hosts</span></div>
      <div class="card stat-card"><span class="num">${fmt(total("deaths_n"))}</span><span class="lbl">deaths</span></div>
      <div class="card stat-card"><span class="num">${fmt(total("new_banks_n"))}</span><span class="lbl">new banks</span></div>
      <div class="card stat-card"><span class="num">${fmt(total("revived_n"))}</span><span class="lbl">revived</span></div>
    </div>
    ${alertsHtml}
    ${dayHtml}`;
}

/* ---------- States tab ---------- */
function renderStates() {
  const S = state.states;
  const el = $("#panel-states");
  if (!S || !S.states) {
    el.innerHTML = `<div class="card"><h2>States</h2><p class="card-sub">State dataset missing. Run <code>scripts/build_ifsc_states.py</code>.</p></div>`;
    return;
  }
  const states = S.states.slice().sort((a, b) => b.branches - a.branches);
  const sel = state.sState || states[0].name;
  state.sState = sel;
  const cur = states.find((s) => s.name === sel) || states[0];

  const topRows = (cur.top || []).map((x) => `<tr>
    <td class="domain"><a class="kundli-link" href="?tab=bank&amp;apex=${encodeURIComponent(x.d)}">${esc(x.d)}</a></td>
    <td class="num">${fmt(x.b)}</td>
    <td class="num">${fmt(x.h)}</td>
    <td class="dim">${esc(x.t || "—")}</td>
  </tr>`).join("");

  el.innerHTML = `
    <div class="card">
      <h2>IFSC coverage by state <span class="count-pill">${fmt(S.total_branches)} branches · ${fmt(S.states_total)} states</span></h2>
      <p class="card-sub">Branch counts and bank presence by state from the IFSC directory (razorpay/ifsc), joined to the .bank.in census. <b>apexes</b> = distinct .bank.in apexes registered by banks operating in the state; <b>with hosts</b> = those with at least one known host. Click a state to see its largest banks.</p>
      <div class="table-wrap" style="max-height:460px">
        <table>
          <thead><tr><th>State</th><th class="num">Branches</th><th class="num">Bank codes</th><th class="num">Apexes</th><th class="num">With hosts</th><th>Largest type</th></tr></thead>
          <tbody>${states.map((s) => {
            const tmax = Object.entries(s.by_type || {}).sort((a, b) => b[1] - a[1])[0];
            return `<tr class="st-row ${s.name === sel ? "on" : ""}" data-state="${esc(s.name)}" style="cursor:pointer">
              <td class="domain">${esc(s.name)}</td>
              <td class="num">${fmt(s.branches)}</td>
              <td class="num">${fmt(s.banks)}</td>
              <td class="num">${fmt(s.apexes)}</td>
              <td class="num">${fmt(s.with_hosts)}</td>
              <td class="dim">${tmax ? esc(tmax[0]) + " (" + fmt(tmax[1]) + ")" : "—"}</td>
            </tr>`;
          }).join("")}</tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <h2>${esc(cur.name)} <span class="count-pill">${fmt(cur.branches)} branches</span></h2>
      <p class="card-sub">${fmt(cur.banks)} IFSC bank codes · ${fmt(cur.apexes)} .bank.in apexes · ${fmt(cur.with_hosts)} with hosts. Largest banks by branch count in ${esc(cur.name)}: · <button type="button" class="linklike" data-copyurl="1">🔗 Copy link</button></p>
      <div class="table-wrap" style="max-height:420px" tabindex="0" role="region" aria-label="Largest banks in ${esc(cur.name)} table">
        <table>
          <thead><tr><th>Bank apex</th><th class="num">Branches</th><th class="num">Hosts</th><th>Type</th></tr></thead>
          <tbody>${topRows}</tbody>
        </table>
      </div>
    </div>`;
  el.querySelectorAll(".st-row").forEach((tr) => tr.addEventListener("click", () => {
    state.sState = tr.dataset.state;
    syncUrl(true);
    renderStates();
  }));
  syncUrl(false);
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
        <li><b>Reports</b> — DNSSEC gap by institution type, public test/UAT estates, HTTPS gap, default hosting hostnames (cPanel, webmail, autodiscover…), hygiene scoreboard, DNS hygiene (DNSSEC chain, CAA, IPv6, nameserver providers, dangling CNAMEs), web &amp; TLS hygiene (headers, HSTS, certificates, trackers), exposed files, bank-type comparison, hall of fame / shame.</li>
        <li><b>Email trust</b> — DMARC policy map (who is spoofable today), SPF strictness, DKIM selector discovery, MTA-STS / TLS-RPT / DANE / BIMI, dormant apex lockdown.</li>
        <li><b>Trivia</b> — oldest and newest banks, biggest estate, longest hostname, default-panel silhouettes, unregistered ghosts.</li>
        <li><b>Cyber incidents</b> — a hand-curated, all-time ledger of public cyber incidents against Indian banks (breach and extortion claims, ransomware, defacements, cyber heists, unauthorised digital transfers, regulator-confirmed cyber penalties). Browse <a href="bank/incidents/">by bank</a> or read the <a href="bank/incidents/timeline.html">chronological timeline</a>; every row carries a claim status and verification level, and a leak-site listing is never treated as proof of a breach.</li>
      </ul>
    </div>

    <div class="card about" id="data">
      <h2>Data &amp; downloads</h2>
      <p class="card-sub">Everything on this site is open data, refreshed daily; each file is rebuilt with the registry.</p>
      <ul>
        <li><b>CSV exports</b> — <a href="data/exports/banks.csv">banks.csv</a> · <a href="data/exports/hosts.csv">hosts.csv</a> · <a href="data/exports/reports.csv">reports.csv</a> · <a href="data/exports/summary.csv">summary.csv</a> · <a href="data/exports/contacts.csv">contacts.csv</a></li>
        <li><b>JSON datasets</b> — <a href="data/incidents.json">incidents.json</a> · <a href="data/lookup.json">lookup.json</a> · <a href="data/banks.json">banks.json</a> · <a href="data/stats.json">stats.json</a> · <a href="master/active-banks.json">active-banks.json</a></li>
        <li><b>For machines</b> — <a href="llms.txt">llms.txt</a> · <a href="llms-full.txt">llms-full.txt</a> · <a href="sitemap.xml">sitemap.xml</a></li>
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
      <p class="about-links"><a href="https://cyber.cashlessconsumer.in/pages/bank-in-report.html">Read the .bank.in Security Audit →</a> · <a href="https://bankin-report.cashlessconsumer.in/">IDRBT registry investigation →</a> · <a href="https://github.com/CCAgentOrg/bank-registry">Source for this site →</a> · <a href="about.html">About &amp; credits (support by Jarvislabs) →</a></p>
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
  syncUrl(false);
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

/* ---------- Find your bank (consumer lookup + inline Bank Kundli) ---------- */
function goCensus(q) {
  state.q = q || "";
  state.status = "all";
  state.page = 1;
  state.view = "banks";
  state.sort = "hosts-desc";
  const el = $("#search");
  if (el) el.value = state.q;
  switchTab("census");
  syncControls();
  renderCensus();
}

const PILL_TIPS = [
  ["DNSSEC", "DNSSEC signs the domain's DNS answers so resolvers can verify they were not tampered with."],
  ["DMARC", "DMARC tells mail services what to do when mail claiming to be from this domain fails authentication: reject = block, quarantine = spam, none = watch only."],
  ["SPF", "SPF lists which servers may send mail for this domain. Strict (-all) rejects all others."],
  ["DKIM", "DKIM adds a digital signature to outgoing mail so receivers can verify it came from the bank's server."],
  ["MTA-STS", "MTA-STS asks other mail servers to deliver mail to this domain only over an encrypted connection."],
  ["DANE", "DANE publishes the mail server's certificate in DNS so senders can verify they reached the right server."],
  ["BIMI", "BIMI displays a verified logo next to the sender name in supporting inboxes."],
  ["CAA", "CAA records list which certificate authorities may issue HTTPS certificates for this domain."],
  ["IPv6", "IPv6 apex = the domain itself has an IPv6 (AAAA) address in DNS."],
  ["security.txt", "security.txt is a standard file where security researchers find a contact to report flaws."],
  ["HTTPS", "HTTPS responses = our probe received an HTTPS response from the domain or its www host."],
];
function pillTip(label) {
  const t = PILL_TIPS.find(([k]) => label.startsWith(k));
  return t ? t[1] : "";
}
function kPill(label, ok) {
  const tip = pillTip(label);
  const ta = tip ? ` title="${esc(tip)}"` : "";
  if (ok === true) return `<span class="kp ok"${ta}>${esc(label)} ✓</span>`;
  if (ok === false) return `<span class="kp bad"${ta}>${esc(label)} ✗</span>`;
  return `<span class="kp"${ta}>${esc(label)} ·</span>`;
}
const yesno = (v) => (v === null || v === undefined || v === "") ? "—" : (v ? "yes" : "no");

function loadLookup() {
  if (state.lookup) { renderBankPanel(); return; }
  if (state.lookupLoading) return;
  state.lookupLoading = true;
  const el = $("#panel-bank");
  if (el) {
    el.innerHTML = `
      <div class="card bank-hero" role="status" aria-live="polite">
        <p class="ov-kicker">Consumer lookup</p>
        <h2>Find your bank</h2>
        <p class="card-sub">Loading the bank lookup index…</p>
        <div class="skel skel-input" aria-hidden="true"></div>
        <div class="skel skel-line" style="max-width:260px;margin-top:10px" aria-hidden="true"></div>
      </div>
      <div class="card" aria-hidden="true">
        <div class="skel skel-line" style="max-width:40%"></div>
        <div class="skel skel-line"></div>
        <div class="skel skel-line" style="max-width:80%"></div>
      </div>`;
  }
  fetch("data/lookup.json")
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
    .then((d) => {
      state.lookup = d;
      state.lookupLoading = false;
      if (state.tab === "bank") renderBankPanel();
    })
    .catch((e) => {
      state.lookupLoading = false;
      if (!el) return;
      el.innerHTML = `<div class="card bank-error" role="alert">
        <h2>Find your bank</h2>
        <p class="card-sub">The bank lookup index could not be loaded (${esc(e.message || "network error")}). Check your connection and try again.</p>
        <button type="button" class="btn-primary" id="bank-retry">Retry loading</button>
      </div>`;
      const btn = el.querySelector("#bank-retry");
      if (btn) btn.addEventListener("click", () => loadLookup());
    });
}

function loadIncidents() {
  if (state.incidents || state.incidentsLoading) return;
  state.incidentsLoading = true;
  fetch("data/incidents.json")
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
    .then((d) => {
      state.incidents = d;
      state.incidentsLoading = false;
      if (state.tab === "bank") renderBankPanel();
      renderOverviewLatest();
      renderPersonaPanel();
    })
    .catch(() => { state.incidentsLoading = false; });
}

function renderOverviewLatest() {
  const box = $("#ov-latest");
  if (!box) return;
  const inc = state.incidents;
  if (!inc) {
    box.innerHTML = `<h3>Latest cyber incidents</h3><p class="card-sub">Loading the latest recorded incidents…</p>`;
    return;
  }
  const recs = inc.incidents || {};
  const rows = Object.values(recs)
    .sort((a, b) => String(b.date).localeCompare(String(a.date)) || String(b.id).localeCompare(String(a.id)))
    .slice(0, 6);
  const cls = inc.status_classes || {};
  const counts = inc.counts || {};
  const items = rows.map((r) => {
    const apex = (r.apexes || [])[0];
    const href = apex ? `bank/incidents/${encodeURIComponent(apex)}.html#${encodeURIComponent(r.id)}` : r.page;
    return `<li><span class="tldate">${esc(r.date)}</span><span><a href="${esc(href)}">${esc(r.title)}</a> <span class="kp ${esc(cls[r.status] || "warn")}">${esc(r.status_label || r.status)}${r.level ? " · " + esc(r.level) : ""}</span></span></li>`;
  }).join("");
  box.innerHTML = `
    <div class="ov-latest-head">
      <h3>Latest cyber incidents</h3>
      <span class="ov-latest-links"><a href="bank/incidents/timeline.html">Full timeline →</a> · <a href="bank/incidents/">By bank →</a></span>
    </div>
    <p class="card-sub">${fmt(counts.incidents || Object.keys(recs).length)} recorded incidents across ${fmt(counts.banks || 0)} banks in the all-time public record — the newest six are below. Every row carries our claim status and links to the bank's incident page or primary source.</p>
    <ul class="ktimeline">${items || `<li><span>No incidents recorded yet.</span></li>`}</ul>
    <p class="knote">A leak-site listing is never proof of a breach. <a href="bank/incidents/">Browse all banks with incidents</a> · <a href="bank/incidents/timeline.html">Open the chronological timeline →</a></p>`;
}

function incidentKsecHtml(a, bankId) {
  const inc = state.incidents;
  if (!inc) return "";
  const recs = inc.incidents || {};
  let ids = (inc.by_apex || {})[a.d];
  if (!ids && bankId) ids = (inc.by_bank || {})[bankId];
  if (!ids || !ids.length) {
    return `<div class="ksec">
      <h3>Cyber incidents <span class="kcount-inline">0</span></h3>
      <p class="knote">No cyber incidents recorded against this bank in the public record. Absence of an entry is not proof of safety. <a href="bank/incidents/${esc(a.d)}.html">Full incident page →</a> · <a href="bank/incidents/timeline.html">All incidents timeline →</a></p>
    </div>`;
  }
  const cls = inc.status_classes || {};
  const rows = ids.map((i) => recs[i]).filter(Boolean).map((r) =>
    `<li><span class="tldate">${esc(r.date_label || r.date)}</span><span>${esc(r.title)} <span class="kp ${esc(cls[r.status] || "warn")}">${esc(r.status_label || r.status)}${r.level ? " · " + esc(r.level) : ""}</span></span></li>`
  ).join("");
  const first = recs[ids[0]] || {};
  const linkApex = (first.apexes || [])[0] || a.d;
  return `<div class="ksec">
      <h3>Cyber incidents <span class="kcount-inline">${ids.length}</span></h3>
      <ul class="ktimeline">${rows}</ul>
      <p class="knote">A leak-site listing is never proof of a breach — every row carries our claim status. <a href="bank/incidents/${esc(linkApex)}.html">Full incident page →</a> · <a href="bank/incidents/timeline.html">All incidents timeline →</a></p>
    </div>`;
}

function searchLookup(q) {
  const L = state.lookup;
  if (!L) return [];
  const s = (q || "").trim().toLowerCase();
  if (s.length < 2) return [];
  let qs = s;
  if (/^[a-z]{4}0[a-z0-9]{0,6}$/.test(s)) qs = s.slice(0, 4);
  const toks = qs.split(/\s+/).filter(Boolean);
  const out = [];
  for (const b of L.banks) {
    const ifsc = (b.ifsc || []).map((c) => c.toLowerCase());
    const aps = (b.apexes || []).map((a) => a.d.toLowerCase());
    const hay = [b.name, ...(b.aliases || []), ...ifsc, ...aps, b.cat || ""].join(" ").toLowerCase();
    if (!toks.every((t) => hay.includes(t))) continue;
    let score = 0;
    const nm = b.name.toLowerCase();
    if (nm === s) score += 100;
    else if (nm.startsWith(s)) score += 60;
    else if (nm.includes(s)) score += 40;
    if (ifsc.includes(s) || ifsc.includes(qs)) score += 80;
    if (aps.includes(s)) score += 90;
    if (b.rbi) score += 4;
    score += Math.min(15, (b.hosts || 0) / 100);
    out.push([score, b]);
  }
  out.sort((a, b) => b[0] - a[0]);
  return out.slice(0, 12).map((x) => x[1]);
}

function searchOthers(q) {
  const L = state.lookup;
  if (!L || !L.others) return [];
  const s = (q || "").trim().toLowerCase();
  if (s.length < 2) return [];
  return L.others.filter((o) => {
    const hay = [o.d, o.name, o.ifn, o.regr, o.ift].join(" ").toLowerCase();
    return hay.includes(s);
  }).slice(0, 12);
}

function resolveBankSelection() {
  const L = state.lookup;
  if (!L) return;
  if (state.bankSel) {
    const b = L.banks.find((x) => x.id === state.bankSel);
    if (!b) {
      if (!state.bankQ) state.bankQ = String(state.bankSel).replace(/-/g, " ");
      state.bankSel = null;
    } else if (state.bankApex && !(b.apexes || []).some((a) => a.d === state.bankApex)) state.bankApex = null;
  }
  if (!state.bankSel && state.bankApex) {
    const d = state.bankApex;
    const b = L.banks.find((x) => (x.apexes || []).some((a) => a.d === d));
    if (b) { state.bankSel = b.id; state.bankQ = ""; }
    else if (!(L.others || []).some((o) => o.d === d)) state.bankApex = null;
  }
}

function renderBankPanel() {
  const L = state.lookup;
  const el = $("#panel-bank");
  if (!L || !el) return;
  resolveBankSelection();
  if (!el.querySelector("#bank-search")) {
    const nApex = L.banks.reduce((n, b) => n + (b.apexes || []).length, 0) + (L.others || []).length;
    el.innerHTML = `
      <div class="card bank-hero">
        <p class="ov-kicker">Consumer lookup · ${fmt(L.banks.length)} active banks · ${fmt(nApex)} domains</p>
        <h2>Find your bank</h2>
        <p class="card-sub">Search by bank name, IFSC code (the first four letters on your cheque, or the full 11-character code) or a <code>.bank.in</code> domain. Every bank opens its <b>Bank Kundli</b> — life record, trust checks, facts and hosts. <span class="nowrap">No match? <button type="button" class="linklike" data-browse-all="1" id="bank-browse-all">Browse all banks A–Z</button>.</span></p>
        <label class="sr-only" for="bank-search">Search banks by name, IFSC code or .bank.in domain</label>
        <input id="bank-search" type="search" autocomplete="off" spellcheck="false" placeholder="Bank name, IFSC or domain…">
        <div class="ov-try"><span>Try:</span>${["SBI", "HDFC", "ICICI", "Axis", "Kotak", "Bank of Baroda"].map((x) => `<button type="button" class="chip" data-bankq="${esc(x)}">${esc(x)}</button>`).join("")}</div>
      </div>
      <div id="bank-results"></div>
      <div id="bank-profile"></div>
      <div id="bank-browse"></div>`;
    const inp = $("#bank-search");
    inp.value = state.bankQ;
    inp.addEventListener("input", () => {
      state.bankQ = inp.value; state.bankSel = null; state.bankApex = null;
      syncUrl(false); renderBankView();
    });
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && inp.value) { e.preventDefault(); inp.value = ""; state.bankQ = ""; syncUrl(false); renderBankView(); }
      else if (e.key === "Enter") {
        const first = $("#bank-results .bank-row");
        if (first) { e.preventDefault(); first.click(); }
      }
    });
    el.querySelectorAll("[data-bankq]").forEach((b) => b.addEventListener("click", () => {
      state.bankQ = b.dataset.bankq; state.bankSel = null; state.bankApex = null;
      inp.value = state.bankQ;
      syncUrl(true); renderBankView();
    }));
    const browseAll = $("#bank-browse-all");
    if (browseAll) browseAll.addEventListener("click", () => {
      state.bankQ = ""; state.bankSel = null; state.bankApex = null; state.browseLetter = "all";
      inp.value = ""; syncUrl(true); renderBankView(); scrollToEl($("#bank-browse"));
    });
    $("#bank-results").addEventListener("click", (e) => {
      const bk = e.target.closest("[data-bankid]");
      if (bk) { selectBank(bk.dataset.bankid); return; }
      const ap = e.target.closest("[data-open-apex]");
      if (ap) { openApex(ap.dataset.openApex); return; }
      const cs = e.target.closest("[data-bankto-census]");
      if (cs) goCensus(state.bankQ.trim());
    });
    $("#bank-profile").addEventListener("click", (e) => {
      if (e.target.closest("#bank-clear")) { clearBankSelection(); return; }
      const pick = e.target.closest("[data-apex-pick]");
      if (pick) { setBankApex(pick.dataset.apexPick, true); return; }
      const show = e.target.closest("[data-showall]");
      if (show) { expandHosts(show); return; }
      const cs = e.target.closest("[data-census-bank]");
      if (cs) goCensus(cs.dataset.censusBank || "");
    });
    $("#bank-browse").addEventListener("click", (e) => {
      const letter = e.target.closest("[data-letter]");
      if (letter) { state.browseLetter = letter.dataset.letter; state.browseShown = 80; state.browseOthersShown = 20; renderBrowse(); return; }
      if (e.target.closest("[data-more-banks]")) { state.browseShown += 80; renderBrowse(); return; }
      if (e.target.closest("[data-more-others]")) { state.browseOthersShown += 40; renderBrowse(); return; }
      const bk = e.target.closest("[data-bankid]");
      if (bk) { selectBank(bk.dataset.bankid); return; }
      const ap = e.target.closest("[data-open-apex]");
      if (ap) openApex(ap.dataset.openApex);
    });
  }
  const inp = $("#bank-search");
  if (inp && inp.value !== state.bankQ) inp.value = state.bankQ;
  renderBankView();
  syncUrl(false);
}

function renderBankView() {
  const L = state.lookup;
  if (!L) return;
  const results = $("#bank-results"), profile = $("#bank-profile"), browse = $("#bank-browse");
  if (!results || !profile || !browse) return;
  const hero = document.querySelector("#panel-bank .bank-hero");
  const searching = !state.bankSel && !state.bankApex && state.bankQ.trim().length >= 2;
  if (hero) hero.classList.toggle("searching", searching);
  if (state.bankSel || state.bankApex) {
    results.innerHTML = "";
    browse.hidden = true; browse.innerHTML = "";
    renderBankProfile();
    return;
  }
  browse.hidden = false;
  profile.innerHTML = "";
  if (searching) {
    browse.hidden = true;
    renderBankResults();
  } else {
    results.innerHTML = "";
    renderBrowse();
  }
}

function renderBankResults() {
  const box = $("#bank-results");
  if (!box) return;
  const q = state.bankQ.trim();
  if (q.length < 2) { box.innerHTML = ""; return; }
  const res = searchLookup(q);
  const others = searchOthers(q);
  if (!res.length && !others.length) {
    const ql = q.toLowerCase();
    const apexHit = ql.endsWith(".bank.in") ? state.banks.find((b) => b.d === ql) : null;
    box.innerHTML = `<div class="card bank-empty"><p class="card-sub">No active bank matched “<b>${esc(q)}</b>”. Try a shorter name or the four-letter IFSC bank code (e.g. <b>HDFC</b> — the first four letters on your cheque).${apexHit ? ` Found the <code>.bank.in</code> domain <button type="button" class="linklike" data-open-apex="${esc(apexHit.d)}">${esc(apexHit.d)} — open its Bank Kundli →</button>` : ""} <button type="button" class="linklike" data-bankto-census="1">Search all ${fmt(state.stats.totals.banks)} .bank.in domains →</button></p></div>`;
    return;
  }
  const total = res.length + others.length;
  const bankRows = res.map((b) => `<button type="button" class="bank-row" data-bankid="${esc(b.id)}">
      <span class="bank-row-name">${esc(b.name)}</span>
      <span class="bank-row-meta">${esc(b.cat)}${b.rbi ? " · RBI-listed" : ""}${b.ticker ? " · NSE: " + esc(b.ticker) : ""}${(b.ifsc || []).length ? " · IFSC " + esc(b.ifsc.join(", ")) : ""} · ${(b.apexes || []).length} .bank.in domain${(b.apexes || []).length === 1 ? "" : "s"}${(b.apexes || []).length ? "" : " · no .bank.in domain yet"}</span>
    </button>`).join("");
  const otherRows = others.map((o) => `<button type="button" class="bank-row" data-open-apex="${esc(o.d)}">
      <span class="bank-row-name mono">${esc(o.d)}</span>
      <span class="bank-row-meta">${esc(o.name || "—")}${o.ift ? " · " + esc(o.ift) : ""} · not yet tied to an active bank</span>
    </button>`).join("");
  box.innerHTML = `<div class="card bank-reslist">
    <p class="meta" role="status">${total} match${total > 1 ? "es" : ""} — choose your bank</p>
    ${bankRows}
    ${otherRows ? `<p class="rsub-h">Other .bank.in domains</p>${otherRows}` : ""}
  </div>`;
}

function selectBank(id) {
  state.bankSel = id; state.bankApex = null; state.bankQ = "";
  const inp = $("#bank-search"); if (inp) inp.value = "";
  syncUrl(true);
  renderBankView();
  scrollToEl($("#bank-profile"));
  const head = $("#bank-profile .bank-head");
  if (head) { head.setAttribute("tabindex", "-1"); head.focus({ preventScroll: true }); }
}

function openApex(d) {
  const L = state.lookup; if (!L) return;
  const b = L.banks.find((x) => (x.apexes || []).some((a) => a.d === d));
  if (b) { state.bankSel = b.id; state.bankApex = d; }
  else { state.bankSel = null; state.bankApex = d; }
  state.bankQ = "";
  const inp = $("#bank-search"); if (inp) inp.value = "";
  syncUrl(true);
  renderBankView();
  scrollToEl($("#bank-profile"));
}

function clearBankSelection() {
  state.bankSel = null; state.bankApex = null; state.bankQ = "";
  const inp = $("#bank-search"); if (inp) inp.value = "";
  syncUrl(true);
  renderBankView();
  scrollToEl($("#bank-browse"));
  if (inp) inp.focus({ preventScroll: true });
}

function scrollToEl(el) {
  if (!el) return;
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  el.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
}

function setBankApex(d, scroll) {
  state.bankApex = d;
  syncUrl(true);
  document.querySelectorAll("#bank-profile [data-apex-pick]").forEach((btn) => {
    const on = btn.dataset.apexPick === d;
    btn.setAttribute("aria-expanded", on ? "true" : "false");
    const tr = btn.closest("tr"); if (tr) tr.classList.toggle("on", on);
  });
  const L = state.lookup;
  const b = L && L.banks.find((x) => x.id === state.bankSel);
  const a = b && (b.apexes || []).find((x) => x.d === d);
  const k = $("#bank-kundli");
  if (k && a && b) {
    k.innerHTML = kundliCard(a, { bankName: b.name, cat: b.cat, rbi: b.rbi, ticker: b.ticker, isin: b.isin, contact: b.contact, legal: b.legal, bankId: b.id });
    if (scroll) scrollToEl(k);
  }
}

function bankLetter(name) {
  const c = String(name || "#").trim().charAt(0).toUpperCase();
  return c >= "A" && c <= "Z" ? c : "#";
}

function renderBrowse() {
  const box = $("#bank-browse");
  const L = state.lookup;
  if (!box || !L) return;
  const letter = state.browseLetter || "all";
  const allBanks = L.banks.filter((b) => letter === "all" || bankLetter(b.name) === letter)
    .slice().sort((a, b) => String(a.name || "").localeCompare(String(b.name || "")));
  const allOthers = (L.others || []).filter((o) => letter === "all" || bankLetter(o.d) === letter)
    .slice().sort((a, b) => String(a.d).localeCompare(String(b.d)));
  const banks = letter === "all" ? allBanks.slice(0, state.browseShown) : allBanks;
  const others = letter === "all" ? allOthers.slice(0, state.browseOthersShown) : allOthers;
  const letters = new Set();
  L.banks.forEach((b) => letters.add(bankLetter(b.name)));
  (L.others || []).forEach((o) => letters.add(bankLetter(o.d)));
  const sortedLetters = Array.from(letters).sort((a, b) => (a === "#") - (b === "#") || a.localeCompare(b));
  const chips = `<button type="button" class="chip${letter === "all" ? " on" : ""}" data-letter="all" aria-pressed="${letter === "all"}">All</button>` +
    sortedLetters.map((l) => `<button type="button" class="chip${letter === l ? " on" : ""}" data-letter="${esc(l)}" aria-pressed="${letter === l}">${esc(l)}</button>`).join("");
  let listHtml = "";
  if (!allBanks.length && !allOthers.length) {
    listHtml = `<p class="card-sub">No bank or domain starts with “${esc(letter)}”. <button type="button" class="linklike" data-letter="all">Show all →</button></p>`;
  } else {
    const groups = {};
    for (const b of banks) {
      const l = bankLetter(b.name);
      (groups[l] ||= []).push(
        `<button type="button" class="brow-item" data-bankid="${esc(b.id)}">
          <span class="brow-name">${esc(b.name)}</span>
          <span class="brow-meta">${esc(b.cat || "")}${b.rbi ? " · RBI-listed" : ""}${(b.ifsc || []).length ? " · IFSC " + esc(b.ifsc.join(", ")) : ""} · ${(b.apexes || []).length} .bank.in domain${(b.apexes || []).length === 1 ? "" : "s"}</span>
        </button>`);
    }
    listHtml += sortedLetters.filter((l) => groups[l]).map((l) =>
      `<section class="bgroup"><h3 class="bletter" aria-hidden="true">${esc(l)}</h3><div class="blist">${groups[l].join("")}</div></section>`).join("");
    if (letter === "all" && allBanks.length > banks.length) {
      listHtml += `<div class="browse-more"><button type="button" class="btn-ghost" data-more-banks="1">Show more banks (${fmt(allBanks.length - banks.length)} remaining)</button></div>`;
    }
    if (allOthers.length) {
      const shownOthers = others.map((o) =>
        `<button type="button" class="brow-item" data-open-apex="${esc(o.d)}">
          <span class="brow-name mono">${esc(o.d)}</span>
          <span class="brow-meta">${esc(o.name || "—")}${o.ift ? " · " + esc(o.ift) : ""} · not yet tied to an active bank</span>
        </button>`).join("");
      listHtml += `<section class="bgroup" id="browse-others"><h3 class="bletter">Other .bank.in domains <span class="count-pill">${fmt(allOthers.length)}</span></h3>
        <p class="card-sub">Domains with a record not yet tied to an active bank in the master register.</p>
        <div class="blist">${shownOthers}</div>
        ${letter === "all" && allOthers.length > others.length ? `<div class="browse-more"><button type="button" class="btn-ghost" data-more-others="1">Show more other domains (${fmt(allOthers.length - others.length)} remaining)</button></div>` : ""}
      </section>`;
    }
  }
  const nApex = L.banks.reduce((n, b) => n + (b.apexes || []).length, 0);
  box.innerHTML = `<div class="card">
    <h2>All banks A–Z</h2>
    <p class="card-sub">${fmt(L.banks.length)} active banks · ${fmt(nApex)} .bank.in domains · ${fmt((L.others || []).length)} other domains. Pick a bank to open its Bank Kundli.</p>
    <div class="browse-tools" role="group" aria-label="Filter by first letter">${chips}</div>
    <p class="meta" role="status">Showing ${fmt(banks.length)} of ${fmt(allBanks.length)} banks · ${fmt(others.length)} of ${fmt(allOthers.length)} other domains${letter === "all" ? " (A–Z)" : " starting " + esc(letter)}</p>
    ${listHtml}
  </div>`;
}

function sortedHosts(d) {
  const hs = (state.byBank.get(d) || []).slice();
  const order = { a: 0, s: 1, d: 2 };
  hs.sort((x, y) => (order[x.s] ?? 3) - (order[y.s] ?? 3) || String(x.f || "").localeCompare(String(y.f || "")) || String(x.d).localeCompare(String(y.d)));
  return hs;
}

function hostRowHtml(h) {
  const sl = { a: "alive", s: "silent", d: "dead" }[h.s] || (h.s || "");
  return `<tr><td class="mono hostcell">${esc(h.d || "")}</td><td class="nowrap"><span class="dot ${esc(h.s || "")}"></span>${esc(sl)}</td><td class="nowrap">${esc(h.f || "")}</td><td class="tcap ktitle">${esc((h.t || "").slice(0, 70))}</td></tr>`;
}

function expandHosts(btn) {
  const d = btn.dataset.showall;
  const card = btn.closest(".kundli-card"); if (!card) return;
  const tb = card.querySelector(".khosts tbody"); if (!tb) return;
  tb.innerHTML = sortedHosts(d).map(hostRowHtml).join("");
  btn.remove();
}

const CONTACT_STATUS_NOTE = {
  no_website: "No public website is on record for this bank yet.",
  unreachable: "We could not reach this bank's website at the last check, so no contact details were extracted.",
  website_only: "The bank's website was reached, but no email address or support number was found on its public pages.",
};

function contactBlock(c) {
  c = c || {};
  const website = String(c.website || "");
  const webOk = /^https?:\/\//i.test(website);
  const webHtml = webOk ? `<a href="${esc(website)}" target="_blank" rel="noopener">${esc(website)}</a>` : "—";
  const emailHtml = (c.emails || []).map((e) => {
    const v = String((e && e.value) || "").trim();
    if (!v) return "";
    return `<a href="mailto:${esc(v)}">${esc(v)}</a><span class="klbl">${esc((e && e.label) || "Email")}</span>`;
  }).filter(Boolean).join("<br>") || "—";
  const phoneHtml = (c.phones || []).map((p) => {
    const v = String((p && p.value) || "").trim();
    if (!v) return "";
    const tel = "tel:" + (v.startsWith("+") ? "+" : "") + v.replace(/\D/g, "");
    return `<a href="${esc(tel)}">${esc(v)}</a><span class="klbl">${esc((p && p.label) || "Phone")}</span>`;
  }).filter(Boolean).join("<br>") || "—";
  let note = "";
  if (CONTACT_STATUS_NOTE[c.status]) {
    note = CONTACT_STATUS_NOTE[c.status] + (c.fetched_at ? ` (last checked ${c.fetched_at})` : "");
  } else if (c.fetched_at) {
    note = `As published on the bank's own website (fetched ${c.fetched_at}).`;
  }
  return `<div class="ksec kcontact-sec">
      <h3>Contact</h3>
      <table class="kfacts">
        <tr><th>Website</th><td>${webHtml}</td></tr>
        <tr><th>Email</th><td>${emailHtml}</td></tr>
        <tr><th>Support numbers</th><td>${phoneHtml}</td></tr>
      </table>
      ${note ? `<p class="knote">${esc(note)}</p>` : ""}
    </div>`;
}

function legalBlock(l) {
  l = l || {};
  const cin = l.cin || {};
  let cinHtml = "—";
  if (cin.status === "found") {
    cinHtml = `<span class="kval">${esc(cin.value)}</span>`;
    if (cin.source_url) cinHtml += ` <a class="klbl" href="${esc(cin.source_url)}" target="_blank" rel="noopener">source ↗</a>`;
    if (cin.note) cinHtml += `<div class="knote">${esc(cin.note)}</div>`;
  } else if (cin.status === "not_applicable") {
    cinHtml = `<span class="klbl">Not applicable</span>`;
    if (cin.source_url) cinHtml += ` <a class="klbl" href="${esc(cin.source_url)}" target="_blank" rel="noopener">source ↗</a>`;
    if (cin.note) cinHtml += `<div class="knote">${esc(cin.note)}</div>`;
  } else if (cin.status === "not_found") {
    cinHtml = `<span class="klbl">Not found</span>${cin.note ? `<div class="knote">${esc(cin.note)}</div>` : ""}`;
  }
  const g = l.gstin || {};
  const vals = g.values || [];
  let gstHtml = "—";
  if (g.status === "found") {
    const rep = g.representative || (vals[0] && vals[0][0]) || "";
    const gcount = Number(g.count || vals.length);
    gstHtml = `<span class="kval">${esc(rep)}</span><div class="kmeta">${esc(String(gcount))} GSTIN${gcount === 1 ? "" : "s"} on record${g.states ? " · " + esc(String(g.states)) + " states" : ""}</div>`;
    if (vals.length > 1) {
      gstHtml += `<details class="kgst-details"><summary>All ${esc(String(vals.length))} GSTINs</summary><ul class="kgst-list">` +
        vals.map((v) => `<li><code>${esc(v[0])}</code> <span class="klbl">${esc(v[1] || "")}</span>${v[2] ? ` · ${esc(v[2])}` : ""}</li>`).join("") +
        `</ul></details>`;
    } else if (vals.length === 1) {
      gstHtml += `<div class="knote">${esc(vals[0][1] || "")}${vals[0][2] ? " · " + esc(vals[0][2]) : ""}</div>`;
    }
    if (g.note) gstHtml += `<div class="knote">${esc(g.note)}</div>`;
    if (g.source_url) gstHtml += `<div class="knote"><a href="${esc(g.source_url)}" target="_blank" rel="noopener">GSTIN directory source ↗</a></div>`;
  } else if (g.status === "ambiguous") {
    gstHtml = `<span class="klbl">Ambiguous</span>${g.note ? `<div class="knote">${esc(g.note)}</div>` : ""}`;
  } else {
    gstHtml = `<span class="klbl">Not found</span>${g.note ? `<div class="knote">${esc(g.note)}</div>` : ""}`;
  }
  let listHtml = `<span class="klbl">Not listed on NSE/BSE (equity)</span>`;
  if (l.listed && l.listing) {
    const li = l.listing || {};
    const links = li.links || {};
    const linkItems = [
      ["NSE quote", links.nse_company],
      ["NSE announcements", links.nse_announcements],
      ["NSE annual reports", links.nse_annual_reports],
      ["BSE announcements", links.bse_announcements],
      ["SEBI filings", links.sebi_filings],
      ["SEBI corporate filings", links.sebi_corporate_filings],
      ["SEBI SCORES", links.sebi_scores],
    ].filter(([, u]) => !!u);
    listHtml = `<div class="kval">NSE: <b>${esc(li.nse_symbol || "")}</b> · BSE: <b>${esc(li.bse_code || "")}</b>${li.isin ? ` · ISIN: ${esc(li.isin)}` : ""}</div>` +
      (li.listing_date ? `<div class="knote">Listed ${esc(li.listing_date)}</div>` : "") +
      `<div class="kfilings">${linkItems.map(([lbl, u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(lbl)}</a>`).join(" · ")}</div>`;
  }
  return `<div class="ksec klegal-sec">
      <h3>Legal &amp; listing</h3>
      <table class="kfacts">
        <tr><th>CIN</th><td>${cinHtml}</td></tr>
        <tr><th>GSTIN</th><td>${gstHtml}</td></tr>
        <tr><th>Listing</th><td>${listHtml}</td></tr>
      </table>
    </div>`;
}

function kundliCard(a, opts = {}) {
  const d = a.d;
  const hs = sortedHosts(d);
  const bankName = opts.bankName || "";
  const st = (a.states || []).map((x) => `${x[0]} (${fmt(x[1])})`).join(", ");
  const facts = [
    ["Registrant", a.regr || "—"],
    ["Born (WHOIS created)", a.created || "—"],
    ["First seen", a.first || "—"],
    ["Our first probe", a.ourfirst || "—"],
    ["Registered", yesno(a.reg)],
    ["Delegated", yesno(a.del)],
    ["DNSSEC signed (WHOIS)", yesno(a.sig)],
    ["Nameservers", (a.nsv || []).length ? a.nsv.join(", ") : (a.nsc ? `${a.nsc} known` : "—")],
    ["In-zone NS", yesno(a.inz)],
    ["IFSC code", a.ic || "—"],
    ["IFSC bank", a.ifn || "—"],
    ["IFSC type", a.ift || "—"],
    ["IFSC branches", a.ifb ? fmt(a.ifb) : "—"],
    ["Sample IFSC", a.ifs || "—"],
    ["IFSC states", st || "—"],
    ["Active-bank master", bankName || "Not yet tied to a bank"],
    ["Category", opts.cat || a.cat || "—"],
    ["RBI listed", opts.rbi === undefined ? "—" : yesno(opts.rbi)],
    ["Stock listing", opts.ticker ? `NSE: ${opts.ticker}${opts.isin ? " · ISIN " + opts.isin : ""}` : "Not listed on NSE"],
  ];
  const factsHtml = facts.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join("");
  const tl = [];
  if (a.created) tl.push(["Birth certificate (WHOIS created)", a.created]);
  if (a.first) tl.push(["First seen in corpus", a.first]);
  if (a.ourfirst) tl.push(["First live in our probe ledger", a.ourfirst]);
  if (a.dl) tl.push(["Dead hosts", String(a.dl)]);
  const tlHtml = tl.length
    ? tl.map(([lbl, dt]) => `<li><span class="tldate">${esc(dt)}</span><span>${esc(lbl)}</span></li>`).join("")
    : `<li><span>No dates recorded</span></li>`;
  const pills = [
    kPill("DNSSEC signed", a.dnssec === "signed"),
    kPill("DMARC " + (a.dmarc || "missing"), a.dmarc === "reject" || a.dmarc === "quarantine"),
    kPill("SPF strict", a.spf === "-"),
    kPill("DKIM", (a.dkim || 0) > 0),
    kPill("MTA-STS", !!a.mta),
    kPill("DANE", !!a.dane),
    kPill("BIMI", !!a.bimi),
    kPill("CAA", !!a.caa),
    kPill("IPv6 apex", !!a.ipv6),
    kPill("security.txt", !!a.sectxt),
    kPill("HTTPS responses", a.https ? true : null),
  ].join("");
  const kpis = [
    ["hosts", fmt(a.h || 0)], ["alive", fmt(a.a || 0)], ["silent", fmt(a.s || 0)],
    ["dead", fmt(a.dl || 0)], ["HTTPS hosts", fmt(a.ht || 0)], ["web grade", a.grade || "—"],
  ].map(([l, v]) => `<div class="kpi"><span class="n">${v}</span><span class="l">${esc(l)}</span></div>`).join("");
  const shown = hs.slice(0, 25).map(hostRowHtml).join("");
  const snapshot = (state.lookup && state.lookup.snapshot) || state.stats.snapshot;
  return `<section class="card kundli-card" id="k-${esc(d)}" aria-label="Bank Kundli for ${esc(d)}">
    <div class="kc-head">
      <div>
        <p class="ov-kicker">Bank Kundli${bankName ? " · " + esc(bankName) : ""}</p>
        <h2 class="kc-domain">${esc(d)}</h2>
        <p class="card-sub">${esc(a.ifn || a.name || bankName || "—")}${(a.ift || opts.cat) ? " · " + esc(a.ift || opts.cat) : ""}${a.ic ? " · IFSC " + esc(a.ic) : ""} · snapshot ${esc(snapshot)}</p>
      </div>
      <div class="kc-actions"><a class="kc-staticlink" href="bank/${opts.bankId ? esc(opts.bankId) + ".html#apex-" + esc(d) : esc(d) + ".html"}">Standalone page ↗</a></div>
    </div>
    <div class="kgrid">${kpis}</div>
    ${opts.contact ? contactBlock(opts.contact) : ""}
    ${opts.legal ? legalBlock(opts.legal) : ""}
    <div class="ksec">
      <h3>Life record</h3>
      <ul class="ktimeline">${tlHtml}</ul>
    </div>
    <div class="ksec">
      <h3>Trust signals</h3>
      <div class="kpills">${pills}</div>
      <details class="kgloss"><summary>What do these checks mean?</summary><ul>${PILL_TIPS.map(([k, v]) => `<li><b>${esc(k)}</b> — ${esc(v)}</li>`).join("")}</ul></details>
    </div>
    ${incidentKsecHtml(a, opts.bankId)}
    <div class="ksec">
      <h3>Facts</h3>
      <table class="kfacts">${factsHtml}</table>
    </div>
    <div class="ksec">
      <h3>Estate <span class="kcount-inline">${fmt(hs.length)} host${hs.length === 1 ? "" : "s"}</span></h3>
      <div class="table-wrap ktable-wrap" tabindex="0" role="region" aria-label="Hosts of ${esc(d)}">
        <table class="khosts">
          <thead><tr><th>Host</th><th>Status</th><th>First seen</th><th class="ktitle">Title</th></tr></thead>
          <tbody>${shown || `<tr><td colspan="4">No hosts recorded</td></tr>`}</tbody>
        </table>
      </div>
      ${hs.length > 25 ? `<button type="button" class="btn-ghost" data-showall="${esc(d)}">Show all ${fmt(hs.length)} hosts</button>` : ""}
      <p class="knote"><a href="?tab=census&amp;q=${encodeURIComponent(d)}&amp;view=banks">Search ${esc(d)} in the census explorer →</a></p>
    </div>
  </section>`;
}

function renderOtherApex(box) {
  const L = state.lookup;
  const o = (L.others || []).find((x) => x.d === state.bankApex);
  if (!o) { box.innerHTML = ""; return; }
  box.innerHTML = `
    <div class="card bank-head">
      <p class="ov-kicker">Bank Kundli · other .bank.in domain</p>
      <h2 class="mono kc-domain">${esc(o.d)}</h2>
      <p class="card-sub">${esc(o.name || "—")}${o.cat ? " · " + esc(o.cat) : ""}${o.ic ? " · IFSC " + esc(o.ic) : ""} — not yet tied to an active bank in the master register.</p>
      <button type="button" class="linklike" id="bank-clear">← All banks</button> · <button type="button" class="linklike" data-copyurl="1" title="Copy a shareable link">🔗 Copy link</button> · <a class="linklike" href="review.html">Help bind this domain to a bank →</a>
    </div>
    ${kundliCard(o, { bankName: "", cat: o.cat || "", rbi: undefined })}`;
  if (state._urlReady) syncUrl(false);
}

function bankFactsBlock(bankId) {
  const D = state.bankFacts;
  const rec = D && D.banks && D.banks[bankId];
  const facts = rec && rec.facts;
  if (!facts) return "";
  const fields = D.fields || {};
  const showVal = (field, v) => {
    if (typeof v === "boolean") return v ? "Yes" : "No";
    if (Array.isArray(v)) return v.join(", ") || "—";
    if (field === "ownership") return String(v || "").replace(/-/g, " ").replace(/^\w/, (c) => c.toUpperCase());
    return String(v ?? "—");
  };
  const rows = Object.keys(fields).filter((f) => facts[f]).map((field) => {
    const f = facts[field];
    const meta = [f.basis === "independently-confirmed" ? "Independently confirmed" : "Official source checked"];
    if (f.as_of) meta.push("as of " + f.as_of);
    if (f.stale) meta.push("review due");
    const seen = new Set();
    const links = (f.sources || []).filter((s) => s.url && !seen.has(s.url) && seen.add(s.url)).slice(0, 3)
      .map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.publisher || s.title || "source")} ↗</a>`).join(" · ");
    return `<tr><th>${esc(fields[field].label || field)}</th><td><b>${esc(showVal(field, f.value))}</b> <span class="klbl">${esc(meta.join(" · "))}</span>${links ? `<div class="knote">Source: ${links}</div>` : ""}</td></tr>`;
  }).join("");
  if (!rows) return "";
  return `<div class="ksec kfacts-sec">
    <h3>Bank profile</h3>
    <table class="kfacts">${rows}</table>
    <p class="knote">Bank-level facts checked by a Scout, two blind Verifiers and a Reviewer. “Official source checked” is weaker than “Independently confirmed”; held or conflicting claims are not shown.</p>
  </div>`;
}

function renderBankProfile() {
  const box = $("#bank-profile");
  if (!box) return;
  const L = state.lookup;
  if (!L) { box.innerHTML = ""; return; }
  if (!state.bankSel && state.bankApex) { renderOtherApex(box); return; }
  const b = L.banks.find((x) => x.id === state.bankSel);
  if (!b) { box.innerHTML = ""; return; }
  const apexes = b.apexes || [];
  let sel = state.bankApex;
  if (!sel || !apexes.some((a) => a.d === sel)) {
    sel = apexes.length ? apexes.slice().sort((x, y) => (y.h || 0) - (x.h || 0))[0].d : null;
    state.bankApex = sel;
  }
  const selApex = apexes.find((a) => a.d === sel) || null;
  const sum = (k) => apexes.reduce((n, a) => n + (a[k] || 0), 0);
  const tot = { h: sum("h"), a: sum("a"), s: sum("s"), dl: sum("dl"), ht: sum("ht"), test: sum("test"), exposed: sum("exposed") };
  const webLinks = (b.web || []).map((w) => `<a href="${esc(w)}" target="_blank" rel="noopener">${esc(w.replace(/^https?:\/\//, "").replace(/\/$/, ""))}</a>`).join(" · ");
  const checks = [];
  if (apexes.length) {
    const dms = apexes.map((a) => a.dmarc || "missing");
    const dmSt = dms.some((x) => x === "none" || x === "missing") ? "bad" : dms.some((x) => x === "quarantine") ? "warn" : "ok";
    const dlist = (items) => `<span class="dlist">${items.join("")}</span>`;
    checks.push({
      st: dmSt, help: "dmarc", title: "Email spoofing protection",
      issue: dmSt === "warn" ? "Email spoofing protection incomplete" : "Email spoofing protection missing",
      text: dmSt === "ok"
        ? `DMARC is set to <b>reject</b> on ${apexes.length > 1 ? `all ${apexes.length} domains` : "its domain"} — mail services block forged messages that claim to be your bank.`
        : `A forged sender is not fully blocked on:${dlist(apexes.map((a) => `<span class="ditem"><span class="mono">${esc(a.d)}</span> → <b>${esc(a.dmarc || "missing")}</b></span>`))}`,
    });
    const spfs = apexes.map((a) => a.spf || "");
    const spSt = spfs.every((x) => x === "-") ? "ok" : spfs.some((x) => x === "-" || x === "~") ? "warn" : "bad";
    checks.push({
      st: spSt, help: "spf", title: "SPF strictness", issue: "SPF not strict on every domain",
      text: spSt === "ok" ? "Every domain ends its SPF record with <code>-all</code> — servers not listed by the bank are told to reject mail." : `SPF is loose or missing on some domains:${dlist(apexes.map((a) => `<span class="ditem"><span class="mono">${esc(a.d)}</span> → <b>${a.spf ? esc(a.spf) + "all" : "no record"}</b></span>`))}`,
    });
    const dk = apexes.filter((a) => (a.dkim || 0) > 0);
    checks.push({
      st: dk.length ? "ok" : "warn", help: "dkim", title: "DKIM email signing", issue: "DKIM signing not found",
      text: dk.length ? `A DKIM signing key was found on ${dk.length} of ${apexes.length} domain${apexes.length > 1 ? "s" : ""}.` : "No DKIM selector was found by our probe — absence is not proof no signing is in use.",
    });
    const signed = apexes.filter((a) => a.dnssec === "signed").length;
    checks.push({
      st: signed === apexes.length ? "ok" : "bad", help: "dnssec", title: "DNSSEC (DNS tamper protection)",
      issue: "DNSSEC tamper protection missing",
      text: signed === apexes.length ? "All of its domains sign their DNS answers so a hijacker can't silently redirect visitors." : `${apexes.length - signed} of ${apexes.length} domain${apexes.length > 1 ? "s" : ""} do not sign DNS answers — an attacker on the network path could redirect visitors to a fake site.`,
    });
    const grades = apexes.map((a) => a.grade).filter(Boolean);
    const rank = { A: 0, B: 1, C: 2, D: 3, F: 4 };
    const worst = grades.slice().sort((x, y) => rank[y] - rank[x])[0] || "";
    const webSt = !worst ? "na" : (worst === "A" || worst === "B") ? "ok" : worst === "C" ? "warn" : "bad";
    checks.push({
      st: webSt, help: "header_grade", title: "Website security",
      issue: webSt === "warn" ? "Website security headers could be stronger" : "Weak website security headers",
      text: `${fmt(tot.ht)} of ${fmt(tot.h)} hosts answered HTTPS in our probe ledger${worst ? `; worst security-header grade on its domains: <b>${esc(worst)}</b>` : ""}.`,
    });
    checks.push({
      st: tot.test > 0 ? "bad" : "ok", help: "testestates", title: "Public test portals",
      issue: "Public test portals exposed",
      text: tot.test > 0 ? `<b>${fmt(tot.test)}</b> test / UAT hostname${tot.test > 1 ? "s resolve" : " resolves"} on the public internet.` : "No public test or UAT hosts found.",
    });
    checks.push({
      st: tot.exposed > 0 ? "bad" : "ok", help: "exposed", title: "Exposed files",
      issue: "Exposed config or backup files",
      text: tot.exposed > 0 ? `<b>${fmt(tot.exposed)}</b> host${tot.exposed > 1 ? "s" : ""} served a file like .env or .git/config that should never be public.` : "No exposed config or backup files found on its hosts.",
    });
  }
  const sym = { ok: "✓", warn: "!", bad: "✗", na: "·" };
  const badChecks = checks.filter((c) => c.st === "bad");
  const warnChecks = checks.filter((c) => c.st === "warn");
  const okChecks = checks.filter((c) => c.st === "ok");
  const verdictSt = badChecks.length ? "bad" : warnChecks.length ? "warn" : "ok";
  const verdictHtml = apexes.length ? `
    <div class="card bank-verdict v-${verdictSt}">
      <h2>In plain English <span class="count-pill ${verdictSt}">${okChecks.length} of ${checks.length} checks pass</span></h2>
      <p class="card-sub">${badChecks.length
        ? `<b>${badChecks.length} red flag${badChecks.length === 1 ? "" : "s"}</b> on this bank's public .bank.in presence: ${badChecks.map((c) => `<b>${esc(c.issue || c.title)}</b>`).join(", ")}.${warnChecks.length ? ` ${warnChecks.length} more item${warnChecks.length === 1 ? "" : "s"} could be stronger.` : ""}`
        : warnChecks.length
          ? `No red flags found; <b>${warnChecks.length} item${warnChecks.length === 1 ? "" : "s"} could be stronger</b>: ${warnChecks.map((c) => `<b>${esc(c.issue || c.title)}</b>`).join(", ")}.`
          : `All ${checks.length} public checks passed — no red flags found on its .bank.in presence today.`}</p>
      <p class="verdict-actions">${sel ? `<a href="bank/incidents/${esc(sel)}.html">Cyber incidents page →</a> · ` : ""}<a href="bank/incidents/timeline.html">All-banks incident timeline →</a> · <a href="?tab=about">What these checks mean &amp; method →</a></p>
      <p class="knote">Observations of public DNS and HTTPS records only — not a security audit, and not a statement that the bank is unsafe. Absence of an incident entry is not proof of safety.</p>
    </div>` : "";
  const checkHtml = checks.map((c) => `
    <li class="tcheck ${c.st}">
      <span class="tstate" aria-hidden="true">${sym[c.st]}</span>
      <div class="tbody"><span class="ttitle">${esc(c.title)}${qh(c.help)}</span><span class="ttext">${c.text}</span></div>
    </li>`).join("");
  const picker = apexes.length > 1 ? `
    <div class="card">
      <h2>Its .bank.in domains <span class="count-pill">${apexes.length}</span></h2>
      <p class="card-sub">Every <code>.bank.in</code> domain we can tie to this bank. Choose a domain to open its Bank Kundli below.</p>
      <div class="table-wrap" tabindex="0" role="region" aria-label="Bank domains table, scroll sideways for more columns">
        <table class="apex-table">
          <thead><tr>
            <th>Domain</th><th class="num">Alive / hosts</th><th>DNSSEC ${qh("dnssec")}</th><th>DMARC ${qh("dmarc")}</th>
            <th>SPF ${qh("spf")}</th><th>Grade ${qh("header_grade")}</th><th class="num">Test hosts ${qh("testestates")}</th><th class="num">Exposed ${qh("exposed")}</th>
          </tr></thead>
          <tbody>${apexes.map((a) => `<tr class="${a.d === sel ? "on" : ""}">
            <td class="domain"><button type="button" class="apex-open" data-apex-pick="${esc(a.d)}" aria-expanded="${a.d === sel}">${esc(a.d)}</button></td>
            <td class="num"><b>${fmt(a.a || 0)}</b><span class="dim"> / ${fmt(a.h || 0)}</span></td>
            <td>${a.dnssec === "signed" ? '<span class="sig">✓ signed</span>' : '<span class="sig no">—</span>'}</td>
            <td>${esc(a.dmarc || "—")}</td>
            <td>${a.spf === "-" ? "-all ✓" : esc(a.spf || "—")}</td>
            <td>${esc(a.grade || "—")}</td>
            <td class="num">${a.test ? `<b style="color:var(--red)">${fmt(a.test)}</b>` : "0"}</td>
            <td class="num">${a.exposed ? `<b style="color:var(--red)">${fmt(a.exposed)}</b>` : "0"}</td>
          </tr>`).join("")}</tbody>
        </table>
      </div>
      <p class="table-hint">Swipe the table sideways for more columns →</p>
    </div>` : "";
  const noApex = `<div class="card"><h2>No .bank.in domain on record</h2>
      <p class="card-sub">We have no <code>.bank.in</code> domain linked to <b>${esc(b.name)}</b> yet. RBI's April 2025 circular requires banks to register and use a <code>.bank.in</code> domain — this one may still be on an older domain.${(b.web || []).length ? " Website on record: " + webLinks + "." : ""}</p>
      <p class="card-sub"><a href="review.html">Help bind its apex on the Review → PR page</a> · <button type="button" class="linklike" data-census-bank="${esc((b.ifsc || [])[0] || b.name)}">search the census</button></p>
    </div>`;
  box.innerHTML = `
    <div class="card bank-head">
      <p class="ov-kicker">Bank profile · snapshot ${esc(L.snapshot || state.stats.snapshot)}</p>
      <h2>${esc(b.name)}</h2>
      <p class="card-sub">${esc(b.cat)}${b.rbi ? " · RBI-listed" : ""}${b.ticker ? ` · NSE <b class="mono">${esc(b.ticker)}</b>` : ""}${(b.ifsc || []).length ? ` · IFSC <b class="mono">${esc(b.ifsc.join(", "))}</b>` : ""}${b.branches ? ` · ${fmt(b.branches)} branches` : ""}${webLinks ? ` · ${webLinks}` : ""}</p>
      <button type="button" class="linklike" id="bank-clear">← All banks</button> · <button type="button" class="linklike" data-copyurl="1" title="Copy a shareable link to this bank profile">🔗 Copy link</button>
    </div>
    ${verdictHtml}
    ${bankFactsBlock(b.id)}
    ${apexes.length ? `
    <div class="card">
      <h2>What we check <span class="count-pill ${verdictSt}">${okChecks.length} of ${checks.length} checks pass</span></h2>
      <p class="card-sub">Plain-language results from today's public audit. Tap a <span class="qhelp qstatic" aria-hidden="true">?</span> for what the term means.</p>
      <ul class="tchecks">${checkHtml}</ul>
    </div>` : ""}
    ${picker}
    <div id="bank-kundli">${selApex ? kundliCard(selApex, { bankName: b.name, cat: b.cat, rbi: b.rbi, ticker: b.ticker, isin: b.isin, contact: b.contact, legal: b.legal, bankId: b.id }) : ""}</div>
    ${apexes.length ? `<p class="card-sub kfootline"><a href="?tab=master">active-bank master</a></p>` : noApex}`;
  if (state._urlReady) syncUrl(false);
}

/* ---------- Help popup (?) ---------- */
function wireHelp() {
  const pop = $("#help-pop");
  if (!pop) return;
  let cur = null;
  const close = (focusBack) => {
    if (pop.hidden) return;
    pop.hidden = true;
    const t = cur;
    if (cur) cur.setAttribute("aria-expanded", "false");
    cur = null;
    if (focusBack && t) t.focus();
  };
  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".qhelp");
    if (btn) {
      e.preventDefault();
      e.stopPropagation();
      if (cur === btn) { close(); return; }
      const h = HELP[btn.dataset.help];
      if (!h) return;
      if (cur) cur.setAttribute("aria-expanded", "false");
      cur = btn;
      btn.setAttribute("aria-expanded", "true");
      pop.innerHTML = `<button type="button" class="help-x" aria-label="Close">×</button><b>${esc(h[0])}</b><p>${esc(h[1])}</p>`;
      pop.hidden = false;
      const r = btn.getBoundingClientRect();
      const pw = Math.min(340, window.innerWidth - 24);
      pop.style.width = pw + "px";
      const ph = pop.offsetHeight || 120;
      let left = r.left + r.width / 2 - pw / 2;
      left = Math.max(12, Math.min(window.innerWidth - pw - 12, left));
      let top = r.bottom + 8;
      if (top + ph > window.innerHeight - 12) top = Math.max(12, r.top - ph - 8);
      pop.style.left = left + "px";
      pop.style.top = top + "px";
      const x = pop.querySelector(".help-x");
      if (x) x.focus({ preventScroll: true });
      return;
    }
    if (!e.target.closest("#help-pop")) close(false);
    else if (e.target.closest(".help-x")) close(true);
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(true); });
}

/* ---------- Wiring ---------- */
function wire() {
  document.querySelectorAll(".tabs [data-tab]").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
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
  wireHelp();
  // Scrollable table regions must be keyboard focusable (axe: scrollable-region-focusable).
  const markScrollRegions = () => document.querySelectorAll(".table-wrap:not([tabindex])").forEach((el) => { el.tabIndex = 0; });
  markScrollRegions();
  new MutationObserver(markScrollRegions).observe(document.getElementById("main") || document.body, { childList: true, subtree: true });
}

init().catch((e) => {
  const main = document.querySelector("main.wrap");
  if (main) main.innerHTML = `<div class="card" role="alert"><h2>The registry could not be loaded</h2><p class="card-sub">${esc(e && e.message ? e.message : "Network or data error")}. Check your connection and reload the page.</p><button type="button" class="btn-primary" onclick="location.reload()">Reload</button></div>`;
});
