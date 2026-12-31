#!/usr/bin/env python3
"""Shared page chrome and theme foundation for the bank-registry static site.

Stdlib only. Every helper returns an HTML fragment string (``head`` returns the
opening document through ``</head>``). Dynamic text is escaped with
``html.escape`` where it enters attributes or text nodes.

Prefix convention
-----------------
``prefix`` is the relative path from the page being written to the site root,
with a trailing slash: ``""`` at the root (index.html), ``"../"`` one level
deep (bank/<apex>.html, monthly/<key>.html, intel/<slug>.html) and
``"../../"`` two levels deep (bank/incidents/<apex>.html). Asset and nav links
are emitted as ``{prefix}assets/site.css``, ``{prefix}hosts/`` and so on.
``docket()`` crumb hrefs are site-root relative too; ``prefix`` is applied.

Stylesheets
-----------
``assets/site.css`` is the single source of truth for the design tokens
(``:root``), base typography and the shared chrome/components (top bar,
docket, footer, cards, tables, tags, prose). Page styles such as
``kundli.css`` load after it and rely on those tokens. Pass extra stylesheet
names via ``extra_css=("kundli.css",)``.

Usage
-----
Full page from a builder (e.g. ``bank/<apex>.html``)::

    from theme import document
    page = document(
        title=f"{apex} — Bank Kundli",
        description=desc,
        prefix="../",
        active="bank",
        crumbs=[("Bankregistry", ""), ("Bank Kundli", "bank/"), (apex, None)],
        snapshot=snapshot,
        extra_css=("kundli.css",),
        body=body_html,
    )

Pieces only (a builder that keeps its own ``<head>``)::

    from theme import topbar, docket, footer, skip_link
    header = topbar(prefix="../", active="bank", snapshot=snapshot)
    trail = docket("../", [("Bankregistry", ""), ("Bank Kundli", "bank/"), (apex, None)])

Pages that need a canonical URL while using ``document()`` can pass it through
``extra_head='<link rel="canonical" href="...">'``, or compose ``head()`` with
the fragment helpers directly.
"""
import html
import json

BASE = "https://bankregistry.cashlessconsumer.in"

FONTS_HREF = (
    "https://fonts.googleapis.com/css2"
    "?family=IBM+Plex+Mono:wght@400;500"
    "&amp;family=IBM+Plex+Sans:wght@400;500;600"
    "&amp;family=Zilla+Slab:wght@500;600;700"
    "&amp;display=swap"
)

# Registry mark: deep-teal tile, highlight rule and a paper "B".
FAVICON = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E"
    "%3Crect width='64' height='64' rx='10' fill='%2307343b'/%3E"
    "%3Crect x='9' y='9' width='46' height='46' rx='3' fill='none' stroke='%23d9ece7' stroke-width='2'/%3E"
    "%3Ctext x='32' y='45' font-family='Georgia,serif' font-size='34' font-weight='700' "
    "text-anchor='middle' fill='%23fbfdfb'%3EB%3C/text%3E"
    "%3C/svg%3E"
)

_NAV = (
    ("hosts", "Host scans", "hosts/"),
    ("bank", "Bank Kundli", "bank/"),
    ("incidents", "Cyber incidents", "bank/incidents/"),
    ("docs", "Docs", "docs/"),
)

_FOOT_COLS = (
    ("Registry", (
        ("Host scans", "hosts/"),
        ("Bank Kundli", "bank/"),
        ("Cyber incidents", "bank/incidents/"),
        ("Docs", "docs/"),
    )),
    ("Reference", (
        ("RBI rules", "regulatory.html"),
        ("Data quality", "quality.html"),
        ("Intel blog", "intel/"),
        ("Monthly reports", "monthly/"),
        ("Review \u2192 PR", "review.html"),
    )),
    ("About", (
        ("About & credits", "about.html"),
        ("Data & agents", "docs/data.html"),
        ("llms.txt", "llms.txt"),
        ("llms-full.txt", "llms-full.txt"),
        ("sitemap", "sitemap.xml"),
    )),
)


def _esc(value):
    return html.escape(str(value), quote=True)


def _root_href(prefix, href):
    """Join a site-root-relative href with the page prefix."""
    if href == "":
        return prefix or "./"
    return (prefix or "") + href


def _snap_chip(snapshot):
    if not snapshot:
        return ""
    return f'<span class="br-snap">Snapshot {_esc(snapshot)}</span>'


def head(title, description, prefix="", *, canonical_path="", jsonld=None,
         extra_css=(), extra_head="", noindex=False):
    """Return ``<!DOCTYPE html>...<head>...</head>`` (no closing ``</html>``)."""
    lines = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>{_esc(title)}</title>",
        f'<meta name="description" content="{_esc(description)}">',
    ]
    if canonical_path:
        path = str(canonical_path)
        if not path.startswith("/"):
            path = "/" + path
        lines.append(f'<link rel="canonical" href="{_esc(BASE + path)}">')
    if noindex:
        lines.append('<meta name="robots" content="noindex,follow">')
    lines.append(
        f'<link rel="alternate" type="text/markdown" '
        f'title="LLM-friendly summary (llms.txt)" href="{BASE}/llms.txt">'
    )
    lines.append(
        f'<link rel="sitemap" type="application/xml" title="Sitemap" '
        f'href="{BASE}/sitemap.xml">'
    )
    lines.append(f'<link rel="icon" href="{FAVICON}">')
    lines.append('<link rel="preconnect" href="https://fonts.googleapis.com">')
    lines.append('<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>')
    lines.append(f'<link href="{FONTS_HREF}" rel="stylesheet">')
    lines.append(f'<link rel="stylesheet" href="{_esc(prefix)}assets/site.css">')
    for name in extra_css:
        lines.append(f'<link rel="stylesheet" href="{_esc(prefix)}assets/{_esc(name)}">')
    lines.append(f'<script src="{_esc(prefix)}assets/theme.js"></script>')
    if extra_head:
        lines.append(extra_head)
    if jsonld is not None:
        blob = json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/")
        lines.append(f'<script type="application/ld+json">{blob}</script>')
    lines.append("</head>")
    return "\n".join(lines)


def skip_link():
    """Return the skip-to-main-content link."""
    return '<a class="skip-link" href="#main">Skip to main content</a>'


def topbar(prefix="", active="", *, snapshot=""):
    """Return the deep-teal top bar: brand mark, four primary links, snapshot chip."""
    links = []
    for key, label, href in _NAV:
        if key == active:
            links.append(
                f'<a class="on" aria-current="page" href="{_esc(prefix + href)}">{label}</a>'
            )
        else:
            links.append(f'<a href="{_esc(prefix + href)}">{label}</a>')
    parts = [
        '<header class="br-head">',
        '  <div class="br-head-in">',
        f'    <a class="br-brand" href="{_esc(prefix or "./")}">'
        '<span class="br-mark" aria-hidden="true">B</span>Bankregistry</a>',
        f'    <nav class="br-nav" aria-label="Primary">{"".join(links)}</nav>',
    ]
    if snapshot:
        parts.append(f"    {_snap_chip(snapshot)}")
    parts.extend(["  </div>", "</header>"])
    return "\n".join(parts)


def docket(prefix, crumbs, *, snapshot=""):
    """Return the registry docket strip: breadcrumb trail plus snapshot chip.

    ``crumbs`` is a list of ``(label, href_or_None)``. Hrefs are relative to the
    site root; ``prefix`` is applied. The last crumb, or any crumb with
    ``href=None``, renders as current-page text.
    """
    items = []
    n = len(crumbs or [])
    for i, (label, href) in enumerate(crumbs or []):
        if href is None:
            current = ' aria-current="page"' if i == n - 1 else ""
            items.append(f"<li><span{current}>{_esc(label)}</span></li>")
        else:
            items.append(f'<li><a href="{_esc(_root_href(prefix, href))}">{_esc(label)}</a></li>')
    snap = _snap_chip(snapshot)
    row = (
        '  <div class="br-docket-in">\n'
        f'    <nav class="br-crumbs" aria-label="Breadcrumb"><ol>{"".join(items)}</ol></nav>'
    )
    if snap:
        row += f"\n    {snap}"
    row += "\n  </div>"
    return '<aside class="br-docket" aria-label="Page context">\n' + row + "\n</aside>"


def footer(prefix=""):
    """Return the full-bleed footer with Registry, Reference and About link columns."""
    cols = []
    for heading, links in _FOOT_COLS:
        lis = "".join(
            f'<li><a href="{_esc(prefix + href)}">{_esc(label)}</a></li>'
            for label, href in links
        )
        cols.append(
            '    <div class="br-fcol">'
            f'<h2>{_esc(heading)}</h2><ul>{lis}</ul></div>'
        )
    return (
        '<footer class="br-foot">\n'
        '  <div class="br-foot-in">\n'
        '    <div class="br-foot-cols">\n'
        + "\n".join(cols)
        + "\n    </div>\n"
        '    <p class="br-foot-note">The bank.in Birth &amp; Death Registry is an '
        "independent public record of .bank.in domains and Indian bank security "
        "posture. Published by "
        '<a href="https://cashlessconsumer.in/" target="_blank" rel="noopener">CashlessConsumer</a>. '
        "Supported by "
        '<a href="https://jarvislabs.ai/" target="_blank" rel="noopener">Jarvislabs</a>.</p>\n'
        "  </div>\n"
        "</footer>"
    )


def document(title, description, prefix="", *, active="", crumbs=None,
             snapshot="", body="", extra_css=(), extra_head="", jsonld=None,
             noindex=False, main_class="br-main", main_id="main"):
    """Return a complete page: head, skip link, top bar, optional docket, main, footer.

    When ``crumbs`` is given a docket is rendered and carries the snapshot chip
    (the top bar omits it there so the snapshot appears once); otherwise the
    top bar carries the snapshot chip.
    """
    has_docket = bool(crumbs)
    chunks = [
        head(
            title,
            description,
            prefix,
            jsonld=jsonld,
            extra_css=extra_css,
            extra_head=extra_head,
            noindex=noindex,
        ),
        "<body>",
        skip_link(),
        topbar(prefix, active, snapshot="" if has_docket else snapshot),
    ]
    if has_docket:
        chunks.append(docket(prefix, crumbs, snapshot=snapshot))
    chunks.append(f'<main id="{_esc(main_id)}" class="{_esc(main_class)}">{body}</main>')
    chunks.append(footer(prefix))
    chunks.append("</body>")
    chunks.append("</html>")
    return "\n".join(chunks)
