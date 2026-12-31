#!/usr/bin/env python3
"""Build the Docs section and the site 404 page.

Reads committed files only (no network):
  data/stats.json, data/catalog.json, data/lookup.json,
  master/bank-facts-schema.json, data/exports/*.csv

Writes:
  docs/index.html        Docs hub
  docs/agents.html       Agents we use
  docs/sources.html      Sources
  docs/methodology.html  Methodology & editorial bar
  docs/data.html         Data & agents
  404.html               Site not-found page (root, noindex)

Deterministic: dates and counts come from the committed data; re-running on
unchanged inputs rewrites identical bytes.
"""
from __future__ import annotations

import csv
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MASTER = ROOT / "master"
OUT = ROOT / "docs"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from theme import document  # noqa: E402

REPO = "https://github.com/CCAgentOrg/bank-registry"
BLOB = REPO + "/blob/main/"
TREE = REPO + "/tree/main/"

EXPORTS = ("banks.csv", "hosts.csv", "contacts.csv", "legal.csv", "reports.csv", "summary.csv")

SUBPAGES = (
    ("index", "Overview", "index.html"),
    ("agents", "Agents we use", "agents.html"),
    ("sources", "Sources", "sources.html"),
    ("methodology", "Methodology", "methodology.html"),
    ("data", "Data & agents", "data.html"),
)


def esc(value):
    return html.escape(str(value), quote=True)


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


STATS = load(DATA / "stats.json", {}) or {}
SNAPSHOT = STATS.get("snapshot", "")
CATALOG = load(DATA / "catalog.json", {}) or {}


def subnav(current):
    parts = []
    for key, label, href in SUBPAGES:
        if key == current:
            parts.append(
                f'<a class="on" aria-current="page" href="{href}">{esc(label)}</a>'
            )
        else:
            parts.append(f'<a href="{href}">{esc(label)}</a>')
    return f'<nav class="br-subnav" aria-label="Docs sections">{"".join(parts)}</nav>'


def head_block(h1, lede):
    return (
        '<header class="dc-head">'
        f"<h1>{h1}</h1>"
        f'<p class="dc-lede">{lede}</p>'
        "</header>"
    )


def render(title, description, body, crumbs):
    return document(
        title=title,
        description=description,
        prefix="../",
        active="docs",
        crumbs=crumbs,
        snapshot=SNAPSHOT,
        extra_css=("docs.css",),
        body=body,
    )


def crumb(label):
    return [("Bankregistry", ""), ("Docs", "docs/"), (label, None)]


def table_wrap(caption, aria_label, head_cells, rows):
    """Same as docs_table with the class-attribute helper kept backslash-free."""
    def cls_attr(cls):
        return f' class="{cls}"' if cls else ""

    thead = "".join(
        f'<th scope="col"{cls_attr(cls)}>{label}</th>' for label, cls in head_cells
    )
    body = []
    for cells in rows:
        tds = "".join(
            f"<td{cls_attr(cls)}>{cell}</td>"
            for (_, cls), cell in zip(head_cells, cells)
        )
        body.append(f"<tr>{tds}</tr>")
    return (
        '<div class="br-table-wrap dc-table-wrap" tabindex="0" role="region" '
        f'aria-label="{esc(aria_label)} table">'
        '<table class="br-table dc-table">'
        f'<caption class="sr-only">{esc(caption)}</caption>'
        f"<thead><tr>{thead}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table></div>"
    )


# ---------------------------------------------------------------------------
# docs/index.html
# ---------------------------------------------------------------------------

GUIDES = (
    ("agents.html", "Agents we use",
     "Which agents research banks and incidents, what they can read and return, "
     "and which decisions stay with a person."),
    ("sources.html", "Sources",
     "Every upstream source the registry reads, what it feeds and how often it "
     "refreshes \u2014 and what we refuse to use."),
    ("methodology.html", "Methodology",
     "How a bank or host enters the registry, what each status, flag and trust "
     "check means, and the editorial bar for incidents."),
    ("data.html", "Data &amp; agents",
     "The dataset catalog, CSV exports, URL patterns, stability notes and "
     "snippets for agents and developers."),
)

REFERENCE = (
    ("../explore.html", "Registry explorer",
     "The full interactive dashboard behind the four hubs: find a bank, detailed "
     "security checks, email trust, changes and the detailed records."),
    ("../about.html", "About &amp; credits",
     "Who publishes the registry, the daily build pipeline, sources and credits."),
    ("../quality.html", "Data quality",
     "Probe coverage and freshness, plus verification status for bank facts and "
     "incidents."),
    ("../regulatory.html", "RBI rules",
     "Each registry signal mapped to the RBI and CERT-In obligation it bears on."),
    ("../review.html", "Review \u2192 PR",
     "Open gaps in the active-bank master, with a form that raises a pull request."),
    ("../monthly/", "Monthly reports",
     "Month-by-month births, discoveries and change events."),
    ("../intel/", "Intel blog",
     "Curated, evidence-backed explainers on what changed in the registry."),
)


def page_index():
    def cards(items):
        return "".join(
            f'<li><h2><a href="{href}">{title}</a></h2><p>{esc(desc)}</p></li>'
            for href, title, desc in items
        )

    body = (
        head_block(
            "Docs",
            "How the registry works: the agents that help research it, the sources "
            "it reads, the rules it applies, and the data it publishes.",
        )
        + subnav("index")
        + '<section class="dc-section" aria-labelledby="d-guides">'
        '<h2 id="d-guides">Guides</h2>'
        f'<ul class="br-index-grid">{cards(GUIDES)}</ul>'
        "</section>"
        + '<section class="dc-section" aria-labelledby="d-ref">'
        '<h2 id="d-ref">Reference</h2>'
        f'<ul class="br-index-grid">{cards(REFERENCE)}</ul>'
        "</section>"
    )
    return render(
        "Docs \u2014 bank.in Birth & Death Registry",
        "Documentation for the .bank.in Birth & Death Registry: agents, sources, "
        "methodology, and the data & agents reference.",
        body,
        [("Bankregistry", ""), ("Docs", None)],
    )


# ---------------------------------------------------------------------------
# docs/agents.html
# ---------------------------------------------------------------------------

ROLES = (
    {
        "name": "Fact Scout",
        "tag": "Read-only",
        "summary": "Researches the requested fields for one bank and returns sourced candidate claims.",
        "rows": (
            ("Charter", f'<a href="{BLOB}agents/bank-facts/scout.md">agents/bank-facts/scout.md</a>'),
            ("Reads", "The task packet from <code>scripts/fact_ops.py packet</code>; public pages via read-only fetches and web search."),
            ("Returns", "<code>scout.json</code>: claims with value, source URLs, a short quote and access date, plus a <code>not_found</code> list."),
            ("Rules", "Never publishes or edits a file. A claim without a source fetched in that run is refused by the gate; unknown is <code>not_found</code>."),
        ),
    },
    {
        "name": "Fact Verifier (two independent passes)",
        "tag": "Blind, read-only",
        "summary": "Two verifiers, A and B, each fetch the Scout's cited sources and return confirm, reject or abstain for every claim.",
        "rows": (
            ("Charter", f'<a href="{BLOB}agents/bank-facts/verifier.md">agents/bank-facts/verifier.md</a>'),
            ("Reads", "The packet and <code>scout.json</code>. Each verifier checks identity, claim support, currency and value shape itself."),
            ("Returns", "<code>verifier-a.json</code> and <code>verifier-b.json</code>; B runs in a separate session without seeing A's output."),
            ("Independence", "Separate sessions and distinct <code>run_id</code>s. <code>fact_agents.py</code> moves Verifier A's files outside the repository while B runs."),
            ("Rules", "A reject from either verifier blocks acceptance; a different value goes to <code>new_claims</code>; abstain is preferred over a guess."),
        ),
    },
    {
        "name": "Fact Reviewer",
        "tag": "Adjudicates a sealed bundle",
        "summary": "Accepts, holds or rejects each Scout claim after reading both verifier verdicts and the source records.",
        "rows": (
            ("Charter", f'<a href="{BLOB}agents/bank-facts/reviewer.md">agents/bank-facts/reviewer.md</a>'),
            ("Reads", "The packet, <code>scout.json</code>, <code>verifier-a.json</code>, <code>verifier-b.json</code>; may spot-check a source."),
            ("Returns", "<code>review.json</code>: one decision per claim with a computed basis and a reason for every hold."),
            ("Rules", "Cannot invent values: an accept must repeat the Scout value. <code>independently-confirmed</code> needs a verifier confirm and the Reviewer's source check; <code>official-source</code> is the weaker label."),
        ),
    },
    {
        "name": "Fact Sentry",
        "tag": "Maintenance triage",
        "summary": "Looks only at changed or due fact sources queued by the deterministic scripts and decides whether a fresh bundle is needed.",
        "rows": (
            ("Charter", f'<a href="{BLOB}agents/bank-facts/sentry.md">agents/bank-facts/sentry.md</a>'),
            ("Reads", "The changed work item from <code>scripts/fact_ops.py plan --json</code> and the source snapshots it references."),
            ("Returns", "Work items classified as no-change, research, identity-event or source-replaced."),
            ("Rules", "Never edits a fact, and never treats a changed page hash alone as proof that a fact changed."),
        ),
    },
    {
        "name": "Fact Quality Steward",
        "tag": "Read-only audit",
        "summary": "Audits benchmark scores, sampled accepted bundles, holds and maintenance health; recommends promote, hold or pause.",
        "rows": (
            ("Charter", f'<a href="{BLOB}agents/bank-facts/quality.md">agents/bank-facts/quality.md</a>'),
            ("Reads", "The frozen benchmark in <code>eval/bank-facts/</code>, recent entries in <code>master/bank-facts-log.json</code> and sampled bundles."),
            ("Returns", "An evaluation record with metrics, findings and a promote / hold / pause recommendation."),
            ("Rules", "Does not edit gold labels or facts. A pause recommendation freezes new applies until a person resolves it."),
        ),
    },
    {
        "name": "Change-intel analyst",
        "tag": "Read-only analyst",
        "summary": "Turns one day's registry change packet into a short list of poster-ready, evidence-backed findings.",
        "rows": (
            ("Charter", f'<a href="{BLOB}agents/change-intel.md">agents/change-intel.md</a>'),
            ("Reads", "<code>cache/change-intel/&lt;date&gt;/intel.json</code> from <code>scripts/change_intel.py collect</code>."),
            ("Returns", "Normalised <code>analyzed.json</code> and <code>notify.md</code> written by <code>scripts/intel_agent.py</code>; on failure it falls back to deterministic candidates."),
            ("Rules", "Passive fetches only; nothing is public until a person approves a rendered poster."),
        ),
    },
)

JOBS = (
    ("Bank-facts batches", "Hourly at :01",
     "Up to 8 banks per run with 3 workers over the plan queue; for each bank, Scout \u2192 Verifier A \u2192 Verifier B \u2192 Reviewer, then the deterministic apply and rebuild."),
    ("Fact source freshness watch", "Hourly at :50",
     "Checks up to 200 oldest monitored source URLs; when content changes it queues a bounded <code>--retry-due</code> batch through the same gate."),
    ("Incident watch", "Daily 11:00 IST",
     "Zo automation following <code>docs/incident-watch.md</code>: discover, verify by direct fetch, curate a batch, <code>validate</code>, then <code>apply --commit --push</code>."),
    ("Change intel", "Daily 10:00 IST",
     "<code>change_intel.py collect</code> \u2192 <code>intel_agent.py analyze</code> \u2192 Telegram digest. Publishing waits for a person to approve the poster."),
    ("Full-estate probe swarm", "Every 20 minutes",
     "1,600 alive hosts per run alternating <code>webprobe.py</code> and <code>exposed.py</code>; deterministic probes, no LLM."),
)


def role_card(r):
    rows = "".join(
        f"<dt>{dt}</dt><dd>{dd}</dd>" for dt, dd in r["rows"]
    )
    return (
        '<article class="br-card dc-role">'
        f'<h3>{esc(r["name"])} <span class="br-tag">{esc(r["tag"])}</span></h3>'
        f"<p>{esc(r['summary'])}</p>"
        f"<dl>{rows}</dl>"
        "</article>"
    )


def page_agents():
    roles = "".join(role_card(r) for r in ROLES)
    jobs_rows = [
        [esc(name), f'<span class="dc-nowrap">{esc(cadence)}</span>', what]
        for name, cadence, what in JOBS
    ]
    jobs_table = table_wrap(
        "Scheduled automations and what each run does",
        "Scheduled jobs",
        [("Job", ""), ("Cadence", ""), ("What runs", "")],
        jobs_rows,
    )

    body = (
        head_block(
            "Agents we use",
            "A small set of read-only research agents helps build and maintain the "
            "registry. Deterministic scripts do the writing, and a person approves "
            "what gets published.",
        )
        + subnav("agents")
        + '<div class="br-callout">'
        "<p><strong>What agents do:</strong> they read a bounded packet, fetch "
        "public sources, and return JSON. Their agent definitions deny editing "
        "and shell access; the orchestrator saves their output to a bundle, and "
        "<code>scripts/fact_ops.py apply</code> (not an LLM) is the only writer of "
        "canonical facts.</p>"
        "<p><strong>What people approve:</strong> a change-intel post is "
        "published only after a person approves the rendered poster; holds and "
        "follow-ups are reviewed by a person; the review queue raises pull "
        "requests for human review. The incident watch applies through its "
        "deterministic gate and reports to Telegram, and its follow-ups stay in "
        "<code>master/incident-watch.json</code> for human review.</p>"
        "</div>"
        + '<section class="dc-section" aria-labelledby="a-model">'
        '<h2 id="a-model">Model and runtime</h2>'
        "<p>The fact roles run through OpenCode project agents under "
        f'<code>.opencode/agents/</code> (<a href="{TREE}.opencode/agents">tree on GitHub</a>), '
        "with standing charters in <code>agents/</code>. The documented default "
        "model for every fact role is <code>jarvislabs/deepseek-v4.1-flash-1214</code> "
        "through Jarvislabs Token Factory, and the change-intel analyst uses the "
        "same model. The scheduled fact batch keeps "
        "<code>opencode-go/deepseek-v4.1-flash</code> as a fallback that is tried "
        "once per role only on non-quota failures; provider quota and rate-limit "
        "failures stop the batch instead of falling through.</p>"
        '<dl class="br-kv dc-kv">'
        "<dt>Default model</dt><dd><code>jarvislabs/deepseek-v4.1-flash-1214</code> (every fact role; change-intel analyst)</dd>"
        "<dt>Fallback model</dt><dd><code>opencode-go/deepseek-v4.1-flash</code>, non-quota failures only</dd>"
        "<dt>Contract</dt><dd>"
        f'<a href="{BLOB}agents/bank-facts/CONTRACT.md">agents/bank-facts/CONTRACT.md</a>'
        " \u2014 entity first, fetch do not recall, source order, no guessing, no personal data</dd>"
        "<dt>Facts guide</dt><dd>"
        f'<a href="{BLOB}docs/bank-facts.md">docs/bank-facts.md</a></dd>'
        "</dl>"
        "</section>"
        + '<section class="dc-section" aria-labelledby="a-roles">'
        '<h2 id="a-roles">The roles</h2>'
        f'<div class="dc-roles">{roles}</div>'
        "</section>"
        + '<section class="dc-section" aria-labelledby="a-jobs">'
        '<h2 id="a-jobs">Scheduled jobs</h2>'
        f"{jobs_table}"
        '<p class="dc-note">Cadences as documented in '
        f'<a href="{BLOB}docs/automation-backlog.md">docs/automation-backlog.md</a>. '
        "The full-estate probe swarm does not call an LLM; it is listed because it "
        "is the other automation that changes registry data.</p>"
        "</section>"
        + '<section class="dc-section" aria-labelledby="a-gates">'
        '<h2 id="a-gates">Human gates and the deterministic gate</h2>'
        "<h3>Sealed bundles and the single writer</h3>"
        "<p><code>scripts/fact_agents.py</code> (one bank) and "
        "<code>scripts/fact_batch.py</code> (the queue) run the four fact roles in "
        "fresh sessions and save each role's JSON in a sealed bundle under "
        "<code>cache/fact-bundles/</code>. <code>scripts/fact_ops.py apply</code> "
        "validates the bundle and writes the canonical fact files: distinct "
        "<code>run_id</code>s for the research passes and the Reviewer, typed "
        "values, fetched source URLs with a quote, no verifier reject, and a "
        "Reviewer value that matches the Scout claim. A rejected or held claim is "
        "logged in <code>master/bank-facts-log.json</code>; an invalid bundle is "
        "refused rather than outvoted, and a bundle that fails writes nothing "
        "tracked.</p>"
        "<h3>Publishing a change-intel post</h3>"
        "<p>Two gates: <code>scripts/change_poster.py render --id &lt;id&gt;</code> "
        "only produces a local, gitignored preview; "
        "<code>scripts/intel_publish.py publish --id &lt;id&gt; --approve --push</code> "
        "runs only after a person reviews that poster and replies to approve it. "
        "The publisher refuses without <code>--approve</code> or without a matching "
        "poster record (sha256), then rebuilds <code>intel/</code>, the feed and "
        "<code>data/intel/index.json</code>.</p>"
        "<h3>Incident ledger updates</h3>"
        "<p>The incident watch curates a batch and runs the deterministic "
        "<code>scripts/incident_watch.py validate</code> before "
        "<code>apply</code>. The gate enforces the editorial bar, canonical bank "
        "ids and apexes, dates, sources and PII-free wording; <code>apply</code> "
        "dedupes, appends to the audit log, rebuilds incidents, Kundli, exports, "
        "quality and llms files, and commits only incident-related paths. No "
        "change means no commit.</p>"
        "<h3>Bank identity and the review queue</h3>"
        "<p><code>master/overrides.json</code> is the only hand-edited decision "
        "file under <code>master/</code>. Open gaps are listed on "
        '<a href="../review.html">Review \u2192 PR</a> and in '
        "<code>master/review-queue.json</code>, where a person can raise a pull "
        "request or submit decisions through <code>scripts/review_submit.py</code>."
        "</p>"
        "<h3>Checks</h3>"
        "<p>The fact pipeline has its own standard-library test suite "
        "(<code>python3 scripts/test_bank_facts.py</code>) covering the gate, the "
        "source-change triage and the benchmark harness; the catalog check "
        "(<code>python3 scripts/check_catalog.py</code>) runs on every refresh.</p>"
        "</section>"
        + '<section class="dc-section" aria-labelledby="a-read">'
        '<h2 id="a-read">Read the charters and runbooks</h2>'
        "<ul>"
        f'<li><a href="{BLOB}agents/bank-facts/CONTRACT.md">Bank-facts agent contract</a> and <a href="{BLOB}agents/bank-facts/CONTRACT.md#sealing-and-independence">sealing and independence</a></li>'
        f'<li><a href="{BLOB}docs/bank-facts.md">docs/bank-facts.md</a> \u2014 fields, gate rules, operating loop, maintenance schedule</li>'
        f'<li><a href="{BLOB}docs/bank-facts-census.md">docs/bank-facts-census.md</a> \u2014 generated coverage census</li>'
        f'<li><a href="{BLOB}docs/incident-watch.md">docs/incident-watch.md</a> \u2014 the incident watch runbook and binding editorial bar</li>'
        f'<li><a href="{BLOB}docs/change-intel.md">docs/change-intel.md</a> \u2014 change-intel flow, two-gate rule, privacy rules</li>'
        f'<li><a href="{BLOB}docs/automation-backlog.md">docs/automation-backlog.md</a> \u2014 active automations and remaining sweep backlog</li>'
        "</ul>"
        "</section>"
    )
    return render(
        "Agents we use \u2014 bank.in Birth & Death Registry",
        "The read-only research agents behind the .bank.in registry: fact scout, "
        "two independent verifiers, reviewer, sentry and quality steward, the "
        "change-intel analyst, and the human gates around them.",
        body,
        crumb("Agents we use"),
    )


# ---------------------------------------------------------------------------
# docs/sources.html
# ---------------------------------------------------------------------------

SOURCES = (
    (
        '<a href="https://github.com/CCAgentOrg/bank-in-domains">CCAgentOrg/bank-in-domains</a>',
        "Daily probe ledger: lifecycle status, our DNS and HTTPS flags, HTTP code, "
        "and the first-seen dates taken from its git history.",
        "Daily upstream",
    ),
    (
        '<a href="https://github.com/captn3m0/bank.in">captn3m0/bank.in</a>',
        "WHOIS and delegation snapshot (<code>domains.csv</code>), passive hostname "
        "corpus (<code>hostnames.txt</code>), upstream live DNS "
        "(<code>hostnames-live.txt</code>) \u2192 <code>data/upstream/</code>.",
        "Daily snapshot",
    ),
    (
        '<a href="https://www.rbi.org.in/commonman/English/Scripts/BanksinIndia.aspx">RBI \u2014 List of Banks in India</a>',
        "RBI-listed banks, categories and website apexes \u2192 "
        "<code>data/upstream/rbi-banklist.json</code> \u2192 "
        "<code>master/active-banks.json</code>.",
        "Daily fetch",
    ),
    (
        '<a href="https://www.dicgc.org.in/insured-banks">DICGC \u2014 List of Insured Banks</a>',
        "Deposit-insurance evidence for the <code>dicgc_insured</code> profile fact, "
        "fetched per claim by the verifiers; not bulk-imported.",
        "Per fact review",
    ),
    (
        '<a href="https://github.com/razorpay/ifsc">razorpay/ifsc</a>',
        "IFSC bank directory: bank codes, names, types and branch counts \u2192 "
        "<code>data/ifsc_dir.json</code>, <code>data/ifsc_map.json</code> and "
        "<code>data/ifsc_states.json</code>.",
        "Manual refresh when a release changes",
    ),
    (
        "Bank websites",
        "Contact directory: website, emails and support numbers from each bank's own "
        "public pages \u2192 <code>data/contacts.json</code> (read-only crawl; "
        "unreachable values stay empty).",
        "Manual or weekly crawl",
    ),
    (
        "<code>master/legal-seed.json</code>",
        "Hand-curated, source-cited CIN and listing data (NSE/BSE symbol, scrip code, "
        "ISIN, listing date, filing links) \u2192 <code>data/legal.json</code>.",
        "Manual when listings change",
    ),
    (
        '<a href="https://www.knowyourgst.com/gst-number-search/by-name-pan/">Public GSTIN directory search</a>',
        "GSTINs on record by state, filtered to the bank's legal name \u2192 "
        "<code>master/gstin-registry.json</code> \u2192 <code>data/legal.json</code>.",
        "Manual rebuild",
    ),
    (
        '<a href="https://www.nseindia.com/">NSE</a> \u00b7 <a href="https://www.bseindia.com/">BSE</a> \u00b7 <a href="https://www.sebi.gov.in/filings.html">SEBI</a>',
        "Listed-bank identity and filing links: NSE equity list, BSE scrip codes, "
        "SEBI filings and SCORES. Links only; no filing content is mirrored.",
        "Refreshed with legal records",
    ),
    (
        'Official registers (RBI, SEBI, MCA, state co-operative registrars, DICGC, gazette, audited annual reports)',
        "Reviewed bank profile facts: legal name, establishment, headquarters, "
        "ownership, parent/sponsor, MD or CEO, co-operative registration, DICGC "
        "cover and former names \u2192 <code>master/bank-facts/</code>. Primary "
        "registers first, the bank's own site next, reputable press only for "
        "history or events.",
        "Hourly source watch, per-field review TTLs",
    ),
    (
        "Public cyber-incident record",
        "Bank disclosures, orders and filings; RBI and CERT-In releases; credible "
        "press; our own passive bench checks \u2192 <code>data/incidents-source.json</code> "
        "(written only by <code>scripts/incident_watch.py apply</code> or "
        "<code>scripts/sweep_merge.py</code>).",
        "Daily watch at 11:00 IST",
    ),
)


def page_sources():
    rows = [[src, feeds, f'<span class="dc-nowrap">{esc(cad)}</span>']
            for src, feeds, cad in SOURCES]
    table = table_wrap(
        "Upstream sources the registry reads and what each feeds",
        "Upstream sources",
        [("Source", ""), ("What it feeds", ""), ("Cadence", "")],
        rows,
    )

    body = (
        head_block(
            "Sources",
            "Every upstream source the registry reads, what it feeds and how often "
            "it is refreshed \u2014 and what we do not use.",
        )
        + subnav("sources")
        + '<section class="dc-section" aria-labelledby="s-table">'
        '<h2 id="s-table">Where the data comes from</h2>'
        f"{table}"
        '<p class="dc-note">File-level detail (role, producer, consumer, schema) is '
        'in <a href="../data/catalog.json">data/catalog.json</a> and on the '
        '<a href="data.html">Data &amp; agents</a> page.</p>'
        "</section>"
        + '<section class="dc-section" aria-labelledby="s-own">'
        '<h2 id="s-own">Our own measurements</h2>'
        "<p>Files under <code>data/probes/</code> are our own measurements, not "
        "upstream data: apex-level DNS and email-trust probes "
        "(<code>scripts/bankprobe.py probe KIND</code>) and estate-scale HTTP/TLS "
        "and exposed-path sweeps (<code>scripts/webprobe.py</code>, "
        "<code>scripts/exposed.py</code>, <code>scripts/benchmarks.py</code>). "
        "Each probe file records its vantage point and run date; coverage and age "
        "are on <a href=\"../quality.html\">Data quality</a> and the definitions "
        "are in <a href=\"methodology.html#trust\">Methodology</a>.</p>"
        "</section>"
        + '<section class="dc-section" aria-labelledby="s-not">'
        '<h2 id="s-not">What we do not use</h2>'
        "<ul>"
        "<li><strong>Leak-site and aggregator listings are never proof of a "
        "breach.</strong> A listing without samples, press, bank or regulator "
        "corroboration is below the bar and stays out of the ledger.</li>"
        "<li><strong>Search snippets, Wikipedia, directories and comparison sites "
        "are leads, never evidence</strong> for a bank fact; a claim needs a "
        "directly fetched source.</li>"
        "<li><strong>Comparitech listings alone.</strong> We fetch the entry's "
        "underlying press article and file only if that source verifies by direct "
        "fetch.</li>"
        "<li><strong>Overseas parent-group events</strong> for foreign banks: "
        "India-nexus only (Indian entity, operations, customers or data, or "
        "RBI/CERT-In action on the Indian entity).</li>"
        "<li><strong>Non-cyber penalties.</strong> An RBI penalty enters the "
        "incident ledger only when the order cites a cyber-security-framework "
        "violation or documents unauthorised e-transactions.</li>"
        "<li><strong>Exposed-path findings</strong> are published as aggregates "
        "only, never as a list of paths or vulnerable hosts.</li>"
        "</ul>"
        '<div class="br-callout"><p><strong>No personal data.</strong> The public '
        "record is PII-free: we write <code>Rs</code> not the rupee symbol, and "
        "never publish customer or employee names, account numbers or identifying "
        "amounts. Public office-holders (MD/CEO) are in scope for profile facts; "
        "no other personal details are.</p></div>"
        "</section>"
        + '<section class="dc-section" aria-labelledby="s-repo">'
        '<h2 id="s-repo">Corrections and reuse</h2>'
        "<p>The registry is generated from the repository at "
        f'<a href="{REPO}">github.com/CCAgentOrg/bank-registry</a>; builders, '
        "charters and the source data are there to read and reuse.</p>"
        "</section>"
    )
    return render(
        "Sources \u2014 bank.in Birth & Death Registry",
        "Upstream sources behind the .bank.in registry: probe ledgers, WHOIS and "
        "DNS snapshots, RBI, DICGC, IFSC, legal and listing records, and the "
        "incident public record.",
        body,
        crumb("Sources"),
    )


# ---------------------------------------------------------------------------
# docs/methodology.html
# ---------------------------------------------------------------------------

INCIDENT_STATUSES = (
    ("verified", "Verified by our bench", "L4", "ok"),
    ("defacement-verified", "Defacement verified", "L4", "ok"),
    ("bank-confirmed", "Bank-confirmed", "L4", "ok"),
    ("regulator-confirmed", "Regulator-confirmed", "L4", "ok"),
    ("reported", "Reported (media / filings)", "L4 when directly verified", "warn"),
    ("under-verification", "Under verification", "per evidence", "warn"),
    ("claim-unverified", "Claim unverified", "L1", "bad"),
)


def facts_schema_table():
    schema = load(MASTER / "bank-facts-schema.json", {}) or {}
    fields = schema.get("fields") or {}
    rows = []
    for key, f in fields.items():
        req = f.get("required") or []
        opt = f.get("optional") or []
        if not req:
            req_txt = "Optional for all banks" if "*" in opt else "Not required"
        elif "*" in req:
            req_txt = "All banks"
        else:
            req_txt = ", ".join(esc(x) for x in req)
        if opt and req:
            if "*" in opt:
                req_txt += " (optional for any other bank)"
            else:
                req_txt += " (optional for " + ", ".join(esc(x) for x in opt) + ")"
        ttl = f.get("ttl_days")
        ttl_txt = f"{int(ttl):,} days" if isinstance(ttl, (int, float)) else "\u2014"
        rows.append([
            f'{esc(f.get("label", key))} <code>{esc(key)}</code>',
            f'<code>{esc(f.get("type", ""))}</code>',
            req_txt,
            esc(ttl_txt),
        ])
    return table_wrap(
        "Reviewed bank profile fact fields, applicability and review TTL",
        "Profile fact fields",
        [("Field", ""), ("Type", ""), ("Required for", ""), ("Review TTL", "num")],
        rows,
    )


def page_methodology():
    status_rows = [
        [
            f'<code>{esc(key)}</code>',
            f'<span class="br-tag {cls}">{esc(label)}</span>',
            esc(level),
        ]
        for key, label, level, cls in INCIDENT_STATUSES
    ]
    status_table = table_wrap(
        "Incident claim statuses, labels and verification levels",
        "Incident statuses",
        [("Status key", ""), ("Label", ""), ("Level", "")],
        status_rows,
    )

    flag_rows = [
        ("1", "Our probe DNS", "A DNS answer was seen in our probe ledger."),
        ("2", "Upstream live", "Resolving in the upstream live-DNS snapshot."),
        ("4", "Our HTTPS", "Answered an HTTPS request in our probe ledger."),
        ("8", "Verified dead", "Probed resolving in our ledger, now answers with no address at the latest recheck."),
        ("16", "In our ledger", "Present in the bank-in-domains probe ledger."),
    ]
    flag_table = table_wrap(
        "Host flag bitmask values and their meaning",
        "Host flags",
        [("Bit", "num"), ("Label", ""), ("Meaning", "")],
        [[esc(a), esc(b), esc(c)] for a, b, c in flag_rows],
    )

    status_defs = (
        ("a \u00b7 alive", "Resolves now (upstream live DNS) or in our probe ledger."),
        ("s \u00b7 silent", "In the ever-seen corpus, no live address at the latest recheck."),
        ("d \u00b7 dead", "Probed resolving in our ledger, now answers with no address (NXDOMAIN or empty answer) at the latest recheck."),
    )
    status_table_hosts = table_wrap(
        "Host lifecycle status codes",
        "Host status codes",
        [("Code", ""), ("Meaning", "")],
        [[f'<code>{esc(a)}</code>', esc(b)] for a, b in status_defs],
    )

    checks = (
        ("DNSSEC", "Whether the zone is signed and the chain of trust from the root validates. The probe also records DNSKEY-without-DS and DS-without-DNSKEY states and the signing algorithms."),
        ("DMARC", "The <code>_dmarc</code> policy: reject, quarantine, none or missing, with the percentage and subdomain policy when published. <em>Enforcing</em> on this site means <code>p=reject</code>."),
        ("SPF", "The <code>v=spf1</code> record's all-qualifier. Strict means <code>-all</code>; <code>~all</code> is soft-fail; <code>?all</code>, <code>+all</code> or no all-qualifier is weak; no record is missing."),
        ("DKIM", "Whether at least one probed selector (default, google, selector1, selector2, mail, dkim, s1, s2, k1, 2048) publishes a key for the domain."),
        ("MTA-STS", "Whether an MTA-STS policy is published for the domain, and its mode (enforce, testing or none)."),
        ("DANE", "Whether TLSA records are published so sending mail servers can pin the TLS certificate."),
        ("BIMI", "Whether a BIMI record is published so supporting mailbox providers can display a brand mark."),
        ("security.txt", "Whether a security contact file is reachable at <code>/.well-known/security.txt</code>."),
        ("HTTPS/TLS", "Estate-level HTTP probe: whether an HTTPS request completed, the letter grade from the response's security headers (HSTS max-age, CSP, X-Frame-Options, nosniff, Referrer-Policy, Permissions-Policy), HSTS preload, HTTP-to-HTTPS redirect, certificate expiry, chain validity, SAN match, weak TLS versions, cookies, trackers, server and CDN."),
        ("IPv6", "Whether the apex, www or both publish AAAA records; the rest of the estate counts as none."),
    )
    checks_dl = "".join(f"<dt>{term}</dt><dd>{desc}</dd>" for term, desc in checks)

    body = (
        head_block(
            "Methodology",
            "How a bank or host enters the registry, what each status, flag and "
            "trust check means, and the editorial bar applied to incidents and "
            "reviewed facts.",
        )
        + subnav("methodology")
        + '<nav class="br-subnav dc-toc" aria-label="On this page">'
        '<a href="#entry">Entry</a><a href="#status">Host status</a>'
        '<a href="#trust">Trust checks</a><a href="#incidents">Incidents</a>'
        '<a href="#facts">Bank facts</a><a href="#limits">Limits</a></nav>'
        + '<section class="dc-section" id="entry" aria-labelledby="m-entry">'
        '<h2 id="m-entry">How a bank or apex enters the registry</h2>'
        "<p>Every <code>.bank.in</code> apex that appears in the WHOIS/delegation "
        "snapshot or owns a hostname in the probe ledger is carried in the census "
        "(<code>data/banks.json</code>, <code>data/stats.json</code>), and every "
        "hostname seen by the upstream passive corpus or our probe ledger is a row "
        "in <code>data/hosts.json</code>.</p>"
        "<p>The active-bank master (<code>master/active-banks.json</code>) is built "
        "by <code>scripts/build_master.py</code> from the RBI List of Banks in "
        "India and the razorpay/ifsc directory, then matched to apexes through "
        "registrant names and IFSC codes. Matched banks get a Bank Kundli page "
        "covering all of their apexes; unmatched apexes stay in the <code>others</code> bucket of "
        "<code>data/lookup.json</code>. Gaps are queued in "
        "<code>master/review-queue.json</code>.</p>"
        "<p>Human decisions on ambiguous matches live in "
        "<code>master/overrides.json</code>, the only hand-edited decision file "
        "under <code>master/</code>. Every other file there is rebuilt. Open gaps "
        'are listed on <a href="../review.html">Review \u2192 PR</a> and can be '
        "raised as a pull request from that page.</p>"
        "</section>"
        + '<section class="dc-section" id="status" aria-labelledby="m-status">'
        '<h2 id="m-status">Host statuses and flags</h2>'
        + status_table_hosts
        + '<p class="dc-note">Definitions follow the project README. A host is '
        "called dead only on NXDOMAIN or NOERROR-without-address (verified against "
        "AAAA); SERVFAIL and timeouts keep the prior verdict. DNS has no death "
        "certificates: the probe ledger freezes each row's result at first "
        "discovery, and the daily recheck tombstones suspects.</p>"
        "<h3>Flag bitmask (<code>fl</code>)</h3>"
        "<p>Each host carries a bitmask of independent facts; the compact tags in "
        "the <a href=\"../hosts/\">Host scans</a> table are these bits.</p>"
        + flag_table
        + "</section>"
        + '<section class="dc-section" id="trust" aria-labelledby="m-trust">'
        '<h2 id="m-trust">Trust check definitions</h2>'
        "<p>Apex-level email and DNS checks come from our read-only probes; the "
        "HTTPS/TLS check is an estate sweep over alive hosts. Each probe file "
        "records its vantage point and run date, and coverage and freshness are "
        'published on <a href="../quality.html">Data quality</a>.</p>'
        f'<dl class="br-kv dc-kv">{checks_dl}</dl>'
        "</section>"
        + '<section class="dc-section" id="incidents" aria-labelledby="m-inc">'
        '<h2 id="m-inc">Cyber-incident editorial bar</h2>'
        "<p>The all-time public record lives in "
        '<a href="../bank/incidents/">Cyber incidents</a> and is bound by these '
        "rules (enforced by <code>scripts/incident_watch.py validate</code>):</p>"
        "<h3>Claim status and verification level</h3>"
        + status_table
        + "<p>Levels: <strong>L4</strong> for bank- or regulator-confirmed, "
        "bench-verified, defacement-verified and credibly reported events; "
        "<strong>L1</strong> for leak-site-only or aggregator-only claims. A strong "
        "status requires L4 and <code>claim-unverified</code> requires L1. A status "
        "is never upgraded without new published evidence cited as a new source URL."
        "</p>"
        "<h3>Rules</h3>"
        "<ul>"
        "<li><strong>Leak-site listing is not proof of a breach.</strong> "
        "Aggregator or monitor claims without samples, press, bank or regulator "
        "corroboration are below the bar.</li>"
        "<li><strong>Every entry needs a primary source</strong> (<code>page</code>) "
        "plus a non-empty <code>sources</code> list. Single-source regional press "
        "is accepted as <code>reported</code> L4 only when the article was directly "
        "fetched and verified.</li>"
        "<li><strong>RBI penalty bar.</strong> A penalty enters only when the order "
        "cites a cyber-security-framework violation (Basic or Comprehensive CSF, "
        "incident reporting, VA/PT, IT governance) or documents actual unauthorised "
        "e-transactions. SMS-Reply-channel-only, KYC, audit and deposit or lending "
        "penalties are dropped.</li>"
        "<li><strong>Comparitech rule.</strong> Never file on a listing alone: "
        "fetch the underlying press article and file <code>reported</code> L4 only "
        "when that source verifies by direct fetch.</li>"
        "<li><strong>Foreign banks:</strong> India-nexus only. Overseas "
        "parent-group events are excluded.</li>"
        "<li><strong>Shared-apex infrastructure</strong> (for example a "
        "state co-operative bank's shared gateway) is filed at apex-bank level, "
        "not copied to member banks without per-bank evidence.</li>"
        "<li><strong>PII-free:</strong> write <code>Rs</code> not the rupee symbol; "
        "no customer or employee names, account numbers or identifying amounts. "
        "Aggregators publish aggregates only.</li>"
        "<li><strong>Identity first:</strong> bank ids and apexes are resolved "
        "before filing; namesake and watch-list traps are checked rather than "
        "guessed.</li>"
        "<li><strong>Exposed-path and vulnerability findings</strong> follow "
        "coordinated-disclosure rules; only aggregates are published.</li>"
        "</ul>"
        '<p class="dc-note">What each signal means for RBI and CERT-In obligations '
        'is on <a href="../regulatory.html">RBI rules</a>.</p>'
        "</section>"
        + '<section class="dc-section" id="facts" aria-labelledby="m-facts">'
        '<h2 id="m-facts">Reviewed bank profile facts</h2>'
        "<p>Profile facts (headquarters, establishment, ownership, MD or CEO, "
        "co-operative registration, DICGC cover, parent or sponsor, former names) "
        "are researched, verified and reviewed, then written only by the "
        "deterministic applier <code>scripts/fact_ops.py apply</code>. The chain is "
        "one Scout, two blind Verifiers in separate sessions, and a Reviewer who "
        "adjudicates the sealed bundle; see "
        '<a href="agents.html">Agents we use</a>.</p>'
        "<ul>"
        "<li><strong>Accepted labels.</strong> <code>independently-confirmed</code> "
        "needs the Scout's sourced claim plus a verifier confirm and no verifier "
        "reject; <code>official-source</code> is the weaker label when a primary "
        "source was checked but no verifier could confirm.</li>"
        "<li><strong>Gate rules.</strong> The research passes and Reviewer must "
        "use distinct run ids; values are type-checked against the schema; sources "
        "need fetched URLs with a short quote and dates; private or local URLs are "
        "refused; a verifier reject makes an accept invalid.</li>"
        "<li><strong>Review TTL.</strong> Facts are re-checked on source change or "
        "field TTL, whichever comes first; a value whose source cannot be "
        "re-verified stays published and is marked review due. Missing coverage is "
        "acceptable; guessing is not.</li>"
        "<li><strong>Schema.</strong> Fields, applicability and TTLs are in "
        f'<a href="{BLOB}master/bank-facts-schema.json">master/bank-facts-schema.json</a>; '
        f'coverage is in <a href="{BLOB}docs/bank-facts-census.md">docs/bank-facts-census.md</a> '
        'and on <a href="../quality.html">Data quality</a>.</li>'
        "</ul>"
        + facts_schema_table()
        + "</section>"
        + '<section class="dc-section" id="limits" aria-labelledby="m-limits">'
        '<h2 id="m-limits">Known limits and disclaimer</h2>'
        "<ul>"
        "<li><strong>Passive, public measurements only.</strong> DNS, WHOIS, public "
        "HTTP/TLS headers and public pages. No logins, credentials, payloads or "
        "scanning of customer systems.</li>"
        "<li><strong>Snapshots, not live monitors.</strong> The registry is rebuilt "
        "daily and individual probe files can be older than the census; each "
        "figure shows its run date and <a href=\"../quality.html\">Data quality</a> "
        "tracks age and coverage.</li>"
        "<li><strong>No record is not an all-clear.</strong> A missing DMARC record "
        "is reported as missing; a clean incident page covers the public record we "
        "hold, not proof that nothing happened.</li>"
        "<li><strong>Identity is an inference.</strong> Apex-to-bank matching "
        "depends on registrant and IFSC evidence; ambiguous cases stay unmatched "
        "or are flagged for review.</li>"
        "<li><strong>Facts go stale.</strong> Reviewed facts carry a review date; "
        "leadership and ownership change, and coverage is incomplete by design.</li>"
        "<li><strong>Not affiliated.</strong> This is an independent public record "
        "published by CashlessConsumer and is not affiliated with RBI, CERT-In, "
        "SEBI, DICGC, any bank or payment network. It is information, not legal or "
        "financial advice.</li>"
        "</ul>"
        "</section>"
    )
    return render(
        "Methodology \u2014 bank.in Birth & Death Registry",
        "Methodology of the .bank.in registry: how banks and hosts enter, host "
        "statuses and flags, trust check definitions, the incident editorial bar "
        "and the bank-facts verification pipeline.",
        body,
        crumb("Methodology"),
    )


# ---------------------------------------------------------------------------
# docs/data.html
# ---------------------------------------------------------------------------

def read_exports():
    out = []
    for name in EXPORTS:
        p = DATA / "exports" / name
        if not p.exists():
            continue
        try:
            with p.open(newline="", encoding="utf-8") as fh:
                reader = csv.reader(fh)
                try:
                    header = next(reader)
                except StopIteration:
                    header = []
                n = sum(1 for _ in reader)
        except (OSError, csv.Error):
            continue
        out.append((name, n, header))
    return out


def catalog_rows():
    rows = []
    for e in CATALOG.get("files", []) or []:
        p = str(e.get("path", ""))
        cls = str(e.get("class", ""))
        if any(ch in p for ch in "*?["):
            path_cell = (
                f'<code>data/{esc(p)}</code> '
                '<span class="dc-muted">(pattern)</span>'
            )
        else:
            path_cell = f'<a href="../data/{esc(p)}">{esc(p)}</a>'
        rows.append([
            path_cell,
            f'<span class="br-tag">{esc(cls)}</span>',
            esc(e.get("role", "")),
            "<code>" + esc(e.get("producer", "")).replace("/", "/\u200b") + "</code>",
            esc(e.get("cadence", "")),
            esc(e.get("consumer", "")),
        ])
    return table_wrap(
        "Every file under data/: class, role, producer, cadence and consumer",
        "Dataset catalog",
        [("Path", ""), ("Class", ""), ("Role", ""), ("Producer", ""),
         ("Cadence", ""), ("Consumer", "")],
        rows,
    )


def page_data():
    lookup = load(DATA / "lookup.json", {}) or {}
    banks_n = len(lookup.get("banks") or [])
    others_n = len(lookup.get("others") or [])
    lookup_schema = lookup.get("schema")
    schema_txt = str(lookup_schema) if lookup_schema is not None else "3"

    start_cards = (
        ("../llms.txt", "llms.txt",
         "Concise LLM-friendly map: snapshot totals, key findings, dataset links, definitions and sources."),
        ("../llms-full.txt", "llms-full.txt",
         "Expanded plain-text digest of totals, report tables, master counts, trivia and the catalog."),
        ("../sitemap.xml", "sitemap.xml",
         "XML sitemap of the public pages with snapshot lastmod dates."),
        ("../data/catalog.json", "data/catalog.json",
         "The manifest of every file under <code>data/</code>: class, role, producer, cadence, consumer and schema."),
        ("../data/intel/index.json", "data/intel/index.json",
         "Machine index of published change-intel posts."),
        ("../intel/feed.xml", "intel/feed.xml",
         "RSS feed of published change-intel posts."),
    )
    cards = "".join(
        f'<li><h2><a href="{href}">{esc(title)}</a></h2><p>{desc}</p></li>'
        for href, title, desc in start_cards
    ) + (
        f'<li><h2><a href="{REPO}">GitHub repository</a></h2>'
        "<p>Source of truth for the builders, catalog, schemas and charters.</p></li>"
    )

    exp_rows = []
    for name, n, header in read_exports():
        cols = ", ".join(f"<code>{esc(c)}</code>" for c in header)
        exp_rows.append([
            f'<a href="../data/exports/{esc(name)}">{esc(name)}</a>',
            f"{n:,}",
            cols or "\u2014",
        ])
    exp_table = table_wrap(
        "CSV exports under data/exports/ with row counts and column names",
        "CSV exports",
        [("File", ""), ("Rows", "num"), ("Columns", "")],
        exp_rows,
    )

    cat = CATALOG
    cat_updated = str(cat.get("updated") or "")
    classes = cat.get("classes") or {}
    class_note = "; ".join(
        f'<strong>{esc(k)}</strong> \u2014 {esc(v)}' for k, v in classes.items()
    )

    url_rows = [
        ("bank/&lt;bank-id&gt;.html", "Bank Kundli — one page per bank, with each .bank.in domain anchored at <code>#apex-&lt;apex&gt;</code>; for example <code>bank/state-bank-of-india.html</code>. Index at <code>bank/</code>."),
        ("bank/&lt;apex&gt;.html", "Unmatched .bank.in domain kundli pages; legacy apex URLs for matched banks are <code>noindex</code> redirect stubs to the bank page anchor."),
        ("bank/incidents/&lt;apex&gt;.html", "Per-apex incident subpage for every apex; clean pages are <code>noindex,follow</code>."),
        ("bank/incidents/timeline.html", "Cross-bank chronological timeline of recorded incidents."),
        ("hosts/", 'The <a href="../hosts/">Host scans</a> hub; the table reads <code>data/hosts.json</code> in the browser.'),
        ("docs/", 'This Documentation section; index at <a href="index.html">docs/index.html</a>.'),
        ("data/lookup.json",
         f"Consumer lookup index, schema {esc(schema_txt)}: "
         f"{banks_n:,} active banks plus {others_n:,} other apexes. One record per bank with compact "
         "contact, legal, trust and estate fields."),
        ("data/incidents.json",
         "Normalised incident index (schema, snapshot, window, counts, status labels, incidents by id) derived from the hand-curated source seed."),
        ("data/probes/&lt;kind&gt;.json",
         "Probe output: <code>{probe, schema, generated_at, vantage, apex_count, summary, results}</code>, results keyed by apex or host."),
        ("data/exports/*.csv", "Flat CSV exports of the main datasets (see the exports table above)."),
        ("bank/?q=&lt;query&gt;", 'Search the <a href="../bank/">Bank Kundli</a> index by bank name, IFSC code or .bank.in domain, for example <a href="../bank/?q=hdfc">bank/?q=hdfc</a>.'),
        ("explore.html?tab=&lt;tab&gt;", 'Deep link into the <a href="../explore.html">Registry explorer</a> (the full interactive dashboard): <code>bank|reports|email|census|changes|states|master|timeline|deaths|trivia|about</code>, for example <a href="../explore.html?tab=reports">explore.html?tab=reports</a>.'),
    ]
    url_table = table_wrap(
        "URL patterns for entities and datasets",
        "URL patterns",
        [("Pattern", ""), ("What it is", "")],
        rows=[[f"<code>{p}</code>", desc] for p, desc in url_rows],
    )

    body = (
        head_block(
            "Data &amp; agents",
            "The machine-readable surface of the registry: entry points, CSV "
            "exports, the dataset catalog, URL patterns, stability notes and "
            "snippets to fetch the data.",
        )
        + subnav("data")
        + '<section class="dc-section" aria-labelledby="dt-start">'
        '<h2 id="dt-start">Start here</h2>'
        f'<ul class="br-index-grid">{cards}</ul>'
        "</section>"
        + '<section class="dc-section" aria-labelledby="dt-exports">'
        '<h2 id="dt-exports">CSV exports</h2>'
        "<p>Every export is regenerated daily from the committed data and lives "
        "under <code>data/exports/</code>. Row counts and "
        "columns below are read from the files at build time.</p>"
        + exp_table
        + "</section>"
        + '<section class="dc-section" aria-labelledby="dt-catalog">'
        '<h2 id="dt-catalog">Dataset catalog</h2>'
        "<p>Every file under <code>data/</code> is classified in "
        f'<a href="../data/catalog.json">data/catalog.json</a>'
        + (f" (updated {esc(cat_updated)})" if cat_updated else "")
        + ". Paths link to the file; entries with a wildcard are directory "
        "patterns. Classes: " + class_note + ".</p>"
        + catalog_rows()
        + '<p class="dc-note">The catalog is checked by <code>python3 '
        "scripts/check_catalog.py</code> on every refresh and in CI: an "
        "uncataloged file, a missing file or a malformed entry fails the build."
        "</p>"
        "</section>"
        + '<section class="dc-section" aria-labelledby="dt-urls">'
        '<h2 id="dt-urls">URL patterns for entities</h2>'
        + url_table
        + "</section>"
        + '<section class="dc-section" aria-labelledby="dt-stability">'
        '<h2 id="dt-stability">Stability notes</h2>'
        "<ul>"
        "<li><strong>Page URLs are stable.</strong> Paths such as "
        "<code>bank/&lt;bank-id&gt;.html</code> (legacy <code>bank/&lt;apex&gt;.html</code> redirects "
        "to the bank page anchor), "
        "<code>bank/incidents/&lt;apex&gt;.html</code>, <code>hosts/</code> and "
        "<code>docs/</code> do not change between snapshots.</li>"
        "<li><strong>JSON is derived, never hand-edited.</strong> Files marked "
        "<code>derived</code> or <code>probe</code> in the catalog are rebuilt by "
        "scripts; <code>static</code> files change only on a manual refresh and "
        "<code>upstream</code> files are daily snapshots of an external source.</li>"
        "<li><strong>Schemas are versioned in the data.</strong> Each dataset "
        "carries a top-level <code>schema</code> field and a snapshot or date "
        "(<code>snapshot</code>, <code>date</code> or <code>generated_at</code>). "
        f"<code>data/lookup.json</code> is schema {esc(schema_txt)}. "
        "A breaking change bumps the schema version rather than changing fields "
        "silently.</li>"
        "<li><strong>The catalog is the manifest.</strong> "
        "<code>data/catalog.json</code> names the producer, cadence, consumer and "
        "schema of every file; new files must be added there to pass the check.</li>"
        "<li><strong>Bank-facts schema.</strong> Fields, applicability, types and "
        "review TTLs live in "
        f'<a href="{BLOB}master/bank-facts-schema.json">master/bank-facts-schema.json</a> '
        "with its own <code>schema</code> and <code>version</code>.</li>"
        "<li><strong>CSV columns grow by appending.</strong> New columns may be "
        "added to an export; existing column names are kept.</li>"
        "<li><strong>No keys, no auth.</strong> Everything is static on GitHub "
        "Pages: plain GET requests work from scripts and agents. Be gentle with "
        "request volume; download the files once rather than polling.</li>"
        "</ul>"
        "</section>"
        + '<section class="dc-section" aria-labelledby="dt-examples">'
        '<h2 id="dt-examples">Examples</h2>'
        "<h3>Fetch with curl</h3>"
        "<pre><code>curl -s https://bankregistry.cashlessconsumer.in/data/stats.json\n"
        "curl -s https://bankregistry.cashlessconsumer.in/data/hosts.json -o hosts.json\n"
        "curl -s https://bankregistry.cashlessconsumer.in/data/lookup.json -o lookup.json</code></pre>"
        "<h3>Read hosts with Python</h3>"
        "<pre><code>import json, urllib.request\n\n"
        "BASE = \"https://bankregistry.cashlessconsumer.in\"\n"
        "hosts = json.load(urllib.request.urlopen(BASE + \"/data/hosts.json\"))\n"
        "alive = [h for h in hosts if h[\"s\"] == \"a\"]\n"
        "dead = [h[\"d\"] for h in hosts if h[\"s\"] == \"d\"]\n"
        "print(len(alive), \"alive;\", len(dead), \"dead\")</code></pre>"
        "<h3>Find a bank in the lookup index</h3>"
        "<pre><code>import json, urllib.request\n\n"
        "lookup = json.load(urllib.request.urlopen(\n"
        "    \"https://bankregistry.cashlessconsumer.in/data/lookup.json\"))\n"
        "matches = [b for b in lookup[\"banks\"] if \"hdfc\" in b[\"name\"].lower()]\n"
        "for b in matches:\n"
        "    print(b[\"id\"], b[\"name\"], b[\"hosts\"], \"hosts\")</code></pre>"
        '<p class="dc-note">For a human-facing search use '
        '<code>https://bankregistry.cashlessconsumer.in/bank/?q=hdfc</code> '
        '(the Bank Kundli index, not JSON), or '
        '<code>https://bankregistry.cashlessconsumer.in/explore.html?tab=bank&amp;q=hdfc</code> '
        'for the interactive explorer.</p>'
        "</section>"
    )
    return render(
        "Data & agents \u2014 bank.in Birth & Death Registry",
        "Machine-readable data of the .bank.in registry: llms.txt, sitemap, CSV "
        "exports, the dataset catalog, URL patterns and fetch examples.",
        body,
        crumb("Data & agents"),
    )


# ---------------------------------------------------------------------------
# 404.html
# ---------------------------------------------------------------------------

def page_404():
    hubs = (
        ("./hosts/", "Host scans",
         "Every .bank.in hostname with its status and probe flags, and the trust "
         "checks across every apex."),
        ("./bank/", "Bank Kundli",
         "Per-bank profile: contact, legal and listing records, reviewed facts and "
         "estate hosts."),
        ("./bank/incidents/", "Cyber incidents",
         "The all-time public record of bank cyber incidents and their verification "
         "status."),
        ("./docs/", "Docs",
         "Agents, sources, methodology and the Data & agents reference."),
    )
    cards = "".join(
        f'<li><h2><a href="{href}">{title}</a></h2><p>{esc(desc)}</p></li>'
        for href, title, desc in hubs
    )
    body = (
        '<div class="br-prose">'
        "<h1>Page not found</h1>"
        "<p>The address you followed is not a page in the registry. It may have "
        "moved, or the link may be mistyped. Start from one of the four hubs:</p>"
        "</div>"
        f'<ul class="br-index-grid">{cards}</ul>'
        '<div class="br-prose">'
        "<h2>Looking for a bank or a host?</h2>"
        "<p>Search by bank name, IFSC code or <code>.bank.in</code> domain on "
        '<a href="./bank/?q=">Find your bank</a>, or browse every hostname '
        'in <a href="./explore.html?tab=census&amp;view=hosts">the census explorer</a>. '
        "The four primary sections are also in the top bar of every page.</p>"
        "</div>"
    )
    return document(
        title="Page not found \u2014 bank.in Birth & Death Registry",
        description="Page not found. Head to Host scans, Bank Kundli, Cyber incidents or Docs.",
        prefix="",
        active="",
        snapshot=SNAPSHOT,
        noindex=True,
        body=body,
    )


# ---------------------------------------------------------------------------

PAGES = (
    ("index.html", page_index),
    ("agents.html", page_agents),
    ("sources.html", page_sources),
    ("methodology.html", page_methodology),
    ("data.html", page_data),
)


def main() -> int:
    OUT.mkdir(exist_ok=True)
    written = []
    for name, fn in PAGES:
        page = fn()
        path = OUT / name
        path.write_text(page + "\n", encoding="utf-8")
        written.append((f"docs/{name}", len(page.splitlines())))

    nf = page_404()
    (ROOT / "404.html").write_text(nf + "\n", encoding="utf-8")
    written.append(("404.html", len(nf.splitlines())))

    for rel, lines in written:
        print(f"wrote {rel} ({lines} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
