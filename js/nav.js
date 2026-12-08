/* Reading pages: the top bar. It stays at the top of the window (CSS position: sticky), slides away while
   the reader scrolls down, and comes back on any scroll up, at the top and at the end of the page.
   On essays its middle line fills as the reader moves through the text. Without this script the bar
   simply stays put. */
(function () {
  var bar = document.querySelector(".read .topbar");
  if (!bar) return;
  document.documentElement.classList.add("js");

  var fill = bar.querySelector(".rule-fill");
  var article = document.getElementById("essay-body");
  var lastY = window.scrollY;
  var ticking = false;

  function update() {
    ticking = false;
    var y = window.scrollY;
    var vh = window.innerHeight;
    var end = document.documentElement.scrollHeight - vh;
    var dy = y - lastY;

    bar.classList.toggle("stuck", y > 8);
    if (y < 160 || y >= end - 40) bar.classList.remove("away");
    else if (dy > 6) bar.classList.add("away");
    else if (dy < -6) bar.classList.remove("away");
    if (Math.abs(dy) > 6 || y < 160) lastY = y;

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
