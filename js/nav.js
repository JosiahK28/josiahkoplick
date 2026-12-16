/* The site header, on every page.
   1. The menu. Without this script the Menu control is a plain link to the footer, which lists every
      destination. With it, Menu opens a panel: focus moves into it, Tab stays inside the bar and the panel,
      Escape or Close shuts it and puts focus back on the control, and the page behind is inert and does not
      scroll.
   2. On essays, a thin gold line along the bar's lower edge fills as the reader moves through the text.
   The bar itself is sticky (CSS) and never hides, so the way out is always in reach. */
(function () {
  var root = document.documentElement;
  root.classList.add("js");
  var bar = document.querySelector(".sitebar");
  if (!bar) return;

  /* ---------- 1. Menu ---------- */
  var btn = bar.querySelector("button.sb-menu");
  var fallback = bar.querySelector("[data-menu-fallback]");
  var panel = document.getElementById("site-menu");

  if (btn && panel) {
    if (fallback) fallback.parentNode.removeChild(fallback);
    btn.hidden = false;
    var label = btn.querySelector(".sb-menu-l");
    var outside = [];
    var timer = 0;

    var isOpen = function () { return btn.getAttribute("aria-expanded") === "true"; };

    // Everything that can take focus while the menu is open, in page order: the bar, then the panel.
    var focusables = function () {
      var all = Array.prototype.slice.call(bar.querySelectorAll("a[href], button:not([hidden])"))
        .concat(Array.prototype.slice.call(panel.querySelectorAll("a[href]")));
      return all.filter(function (el) { return el.offsetWidth > 0 || el.offsetHeight > 0; });
    };

    var open = function () {
      clearTimeout(timer);
      panel.hidden = false;
      // One frame later, so the panel's entrance transition runs.
      requestAnimationFrame(function () { panel.classList.add("open"); });
      btn.setAttribute("aria-expanded", "true");
      if (label) label.textContent = "Close";
      root.classList.add("menu-open");
      outside = Array.prototype.filter.call(document.body.children, function (el) {
        return el !== bar && el !== panel && el.tagName !== "SCRIPT";
      });
      outside.forEach(function (el) { el.inert = true; });
      var first = panel.querySelector("a[href]");
      if (first) first.focus({ preventScroll: true });
    };

    var close = function (restore) {
      if (!isOpen()) return;
      panel.classList.remove("open");
      btn.setAttribute("aria-expanded", "false");
      if (label) label.textContent = "Menu";
      root.classList.remove("menu-open");
      outside.forEach(function (el) { el.inert = false; });
      outside = [];
      timer = setTimeout(function () { panel.hidden = true; }, 240);
      // preventScroll: the bar is sticky, and scroll-padding-top would otherwise pull the page up to "reveal" it.
      if (restore) btn.focus({ preventScroll: true });
    };

    btn.addEventListener("click", function () {
      if (isOpen()) close(true); else open();
    });

    document.addEventListener("keydown", function (e) {
      if (!isOpen()) return;
      if (e.key === "Escape") {
        e.preventDefault();
        close(true);
        return;
      }
      if (e.key !== "Tab") return;
      // Tab is moved here, not left to the browser: the bar is sticky, and the browser would scroll the page
      // (behind the panel) to "reveal" a bar link under scroll-padding-top. Focus stays in the bar and panel.
      var list = focusables();
      if (!list.length) return;
      e.preventDefault();
      var i = list.indexOf(document.activeElement);
      var next = e.shiftKey ? (i <= 0 ? list.length - 1 : i - 1) : (i < 0 || i === list.length - 1 ? 0 : i + 1);
      list[next].focus({ preventScroll: true });
    });

    // A link inside the panel (including one to this page) closes it; so does a tap on the empty space.
    panel.addEventListener("click", function (e) {
      if (e.target === panel) close(true);
      else if (e.target.closest && e.target.closest("a")) close(false);
    });

    // Wide windows show every destination in the bar and no Menu control: shut the panel if the window grows.
    var wide = window.matchMedia("(min-width: 64rem)");
    var onWide = function () { if (wide.matches) close(false); };
    if (wide.addEventListener) wide.addEventListener("change", onWide);
    else if (wide.addListener) wide.addListener(onWide);
  }

  /* ---------- 2. Reading line (essays) and the bar's shadow once the page has moved ---------- */
  var fill = bar.querySelector(".rule-fill");
  var article = document.getElementById("essay-body");
  var ticking = false;

  function update() {
    ticking = false;
    var y = window.scrollY;
    bar.classList.toggle("is-scrolled", y > 4);
    if (fill && article) {
      var vh = window.innerHeight;
      var top = article.getBoundingClientRect().top + y;
      var span = Math.max(1, article.offsetHeight - vh * 0.6);
      var p = Math.min(1, Math.max(0, (y - top + vh * 0.4) / span));
      fill.style.setProperty("--read", p.toFixed(4));
    }
  }

  window.addEventListener("scroll", function () {
    if (!ticking) { ticking = true; requestAnimationFrame(update); }
  }, { passive: true });
  window.addEventListener("resize", update);
  update();
})();
