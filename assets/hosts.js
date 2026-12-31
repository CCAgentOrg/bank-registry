/* Host scans hub: client-side search, status filter and paging over
   data/hosts.json. The first 50 rows are server-rendered by
   scripts/build_hosts.py as a no-JS fallback; this script matches that
   markup so the default view does not change when the data loads. */
(function () {
  "use strict";

  var PAGE_SIZE = 50;

  var STATUS = {
    a: ["alive", "ok"],
    s: ["silent", "warn"],
    d: ["dead", "bad"]
  };

  var FLAGS = [
    [1, "our DNS", "info", "Our probe DNS: a DNS answer was seen in our probe ledger"],
    [2, "up live", "ok", "Upstream live: resolving in the upstream live-DNS snapshot"],
    [4, "our HTTPS", "ok", "Our HTTPS: answered an HTTPS request in our probe ledger"],
    [8, "dead", "bad", "Verified dead: probed resolving in our ledger, now answers with no address"],
    [16, "ledger", "", "In our ledger: present in the bank-in-domains probe ledger"]
  ];

  var table = document.getElementById("host-table");
  var tbody = document.getElementById("host-rows");
  var search = document.getElementById("host-search");
  var statusSel = document.getElementById("host-status");
  var countEl = document.getElementById("host-count");
  var prevBtn = document.getElementById("host-prev");
  var nextBtn = document.getElementById("host-next");
  var pageEl = document.getElementById("host-page");
  var controls = document.getElementById("host-controls");
  var pager = document.getElementById("host-pager");
  if (!table || !tbody || !search || !statusSel || !countEl || !prevBtn || !nextBtn || !pageEl) {
    return;
  }

  var rows = [];       // [{d, a, s, f, fl, hay}]
  var filtered = [];
  var page = 0;
  var timer = null;

  function fmtNum(n) {
    return Number(n).toLocaleString("en-US");
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = text; }
    return node;
  }

  function rowNode(h) {
    var tr = document.createElement("tr");

    var tdHost = el("td", "hs-host");
    tdHost.appendChild(el("span", "mono", h.d || ""));
    tr.appendChild(tdHost);

    var tdApex = el("td", "hs-apex");
    var link = el("a", "", h.a || "");
    link.href = "../bank/" + (h.a || "") + ".html";
    tdApex.appendChild(link);
    tr.appendChild(tdApex);

    var st = STATUS[h.s] || [h.s || "unknown", ""];
    var tdStatus = el("td");
    tdStatus.appendChild(el("span", ("br-tag " + st[1]).trim(), st[0]));
    tr.appendChild(tdStatus);

    tr.appendChild(el("td", "mono hs-date", h.f || "\u2014"));

    var tdFlags = el("td");
    var wrap = el("span", "hs-flags");
    var any = false;
    var fl = h.fl || 0;
    for (var i = 0; i < FLAGS.length; i++) {
      var bit = FLAGS[i][0];
      if (fl & bit) {
        any = true;
        var tag = el("span", ("br-tag " + FLAGS[i][2]).trim(), FLAGS[i][1]);
        tag.title = FLAGS[i][3];
        wrap.appendChild(tag);
      }
    }
    if (any) {
      tdFlags.appendChild(wrap);
    } else {
      tdFlags.appendChild(el("span", "hs-none", "\u2014"));
    }
    tr.appendChild(tdFlags);
    return tr;
  }

  function applyFilter() {
    var q = (search.value || "").trim().toLowerCase();
    var st = statusSel.value || "";
    filtered = [];
    for (var i = 0; i < rows.length; i++) {
      var h = rows[i];
      if (st && h.s !== st) { continue; }
      if (q && h.hay.indexOf(q) === -1) { continue; }
      filtered.push(h);
    }
    page = 0;
    render();
  }

  function render() {
    var total = filtered.length;
    var pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    if (page > pages - 1) { page = pages - 1; }
    if (page < 0) { page = 0; }
    var start = page * PAGE_SIZE;
    var end = Math.min(total, start + PAGE_SIZE);

    var frag = document.createDocumentFragment();
    for (var i = start; i < end; i++) {
      frag.appendChild(rowNode(filtered[i]));
    }
    while (tbody.firstChild) { tbody.removeChild(tbody.firstChild); }
    tbody.appendChild(frag);

    if (total === 0) {
      countEl.textContent = "No hosts match this search. Try a shorter term or another status.";
    } else if (pageEl) {
      var base = "Showing " + fmtNum(start + 1) + "\u2013" + fmtNum(end) +
        " of " + fmtNum(total) + " hosts";
      if (search.value.trim() || statusSel.value) {
        base += " matching your filter";
      }
      countEl.textContent = base;
    }
    if (pageEl) {
      pageEl.textContent = "Page " + fmtNum(page + 1) + " of " + fmtNum(pages);
    }
    prevBtn.disabled = page <= 0;
    nextBtn.disabled = end >= total;
  }

  function onSearchInput() {
    if (timer) { clearTimeout(timer); }
    timer = setTimeout(applyFilter, 90);
  }

  prevBtn.addEventListener("click", function () {
    if (page > 0) { page -= 1; render(); }
  });
  nextBtn.addEventListener("click", function () {
    var pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    if (page < pages - 1) { page += 1; render(); }
  });
  search.addEventListener("input", onSearchInput);
  statusSel.addEventListener("change", applyFilter);

  if (window.fetch) {
    fetch("../data/hosts.json")
      .then(function (res) {
        if (!res.ok) { throw new Error("HTTP " + res.status); }
        return res.json();
      })
      .then(function (data) {
        if (!Array.isArray(data)) { throw new Error("unexpected shape"); }
        rows = data.map(function (h) {
          var d = h && h.d ? String(h.d) : "";
          var a = h && h.a ? String(h.a) : "";
          return {
            d: d,
            a: a,
            s: h && h.s ? String(h.s) : "",
            f: h && h.f ? String(h.f) : "",
            fl: h && h.fl ? Number(h.fl) : 0,
            hay: (d + " " + a).toLowerCase()
          };
        });
        rows.sort(function (x, y) {
          return x.d < y.d ? -1 : (x.d > y.d ? 1 : 0);
        });
        filtered = rows.slice();
        if (controls) { controls.hidden = false; }
        if (pager) { pager.hidden = false; }
        render();
      })
      .catch(function () {
        countEl.textContent =
          "Could not load data/hosts.json. The " + fmtNum(tbody.children.length) +
          " hosts shown are the static fallback; reload to try again.";
      });
  }
})();
