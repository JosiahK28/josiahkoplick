/* Reading pages: the top bar. It stays at the top of the window (CSS position: sticky), slides away while
   the reader scrolls down, and comes back on a deliberate scroll up, at the top and at the end of the page.
   On essays its middle line fills as the reader moves through the text. Without this script the bar
   simply stays put. */
(function () {
  var bar = document.querySelector(".read .topbar");
  if (!bar) return;
  document.documentElement.classList.add("js");

  var fill = bar.querySelector(".rule-fill");
  var article = document.getElementById("essay-body");
  var lastY = window.scrollY;
  var up = 0;
  var ticking = false;

  function update() {
    ticking = false;
    var y = window.scrollY;
    var vh = window.innerHeight;
    var end = document.documentElement.scrollHeight - vh;
    var dy = y - lastY;

    bar.classList.toggle("stuck", y > 8);
    /* Reading down hides it at once. Coming back takes a deliberate scroll up (about a thumb's flick),
       so the small back-and-forth of reading never flashes it in. */
    if (y < 160 || y >= end - 40) { bar.classList.remove("away"); up = 0; }
    else if (dy > 0) { bar.classList.add("away"); up = 0; }
    else if (dy < 0) { up -= dy; if (up > 70) bar.classList.remove("away"); }
    lastY = y;

    if (fill && article) {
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
