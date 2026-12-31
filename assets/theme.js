/* Light/dark theme controller for Bankregistry.
   Loaded synchronously in <head> so the palette is set before first paint.
   No dependencies; safe if loaded twice. */
(function () {
  "use strict";

  var KEY = "br-theme";
  var root = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  if (window.__brThemeLoaded) return;
  window.__brThemeLoaded = true;

  function storedTheme() {
    try {
      var v = localStorage.getItem(KEY);
      return v === "light" || v === "dark" ? v : null;
    } catch (e) {
      return null;
    }
  }

  function preferredTheme() {
    var stored = storedTheme();
    if (stored) return stored;
    return mq && mq.matches ? "dark" : "light";
  }

  function currentTheme() {
    return root.dataset.theme === "dark" ? "dark" : "light";
  }

  function applyTheme(theme) {
    root.dataset.theme = theme;
  }

  applyTheme(preferredTheme());

  function labelButtons() {
    var next = currentTheme() === "dark" ? "light" : "dark";
    var label = next === "dark" ? "Switch to dark theme" : "Switch to light theme";
    var buttons = document.querySelectorAll(".br-theme-toggle");
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].setAttribute("aria-label", label);
      buttons[i].setAttribute("title", label);
    }
  }

  function toggleTheme() {
    var next = currentTheme() === "dark" ? "light" : "dark";
    applyTheme(next);
    try {
      localStorage.setItem(KEY, next);
    } catch (e) {}
    labelButtons();
  }

  var ICONS =
    '<svg class="br-icon br-icon-moon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>' +
    '<svg class="br-icon br-icon-sun" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';

  function mountToggle() {
    var bars = document.querySelectorAll(".br-head-in");
    for (var i = 0; i < bars.length; i++) {
      var bar = bars[i];
      if (!bar.closest(".br-head")) continue;
      if (bar.querySelector(".br-theme-toggle")) continue;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "br-theme-toggle";
      btn.setAttribute("data-theme-toggle", "");
      btn.innerHTML = ICONS;
      btn.addEventListener("click", toggleTheme);
      bar.appendChild(btn);
    }
    labelButtons();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mountToggle);
  } else {
    mountToggle();
  }

  if (mq) {
    var onSchemeChange = function () {
      if (storedTheme()) return;
      applyTheme(mq.matches ? "dark" : "light");
      labelButtons();
    };
    if (mq.addEventListener) mq.addEventListener("change", onSchemeChange);
    else if (mq.addListener) mq.addListener(onSchemeChange);
  }
})();
