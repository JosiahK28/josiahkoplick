/* Reading pages: dark by default, or parchment if the reader chose it. Loaded in <head> so the choice is in
   place before the first paint (no flash). The button under the title ("Parchment page") switches it and the
   choice is remembered on this device. */
(function () {
  var KEY = "read-theme";
  var root = document.documentElement;
  var stored = null;
  try { stored = localStorage.getItem(KEY); } catch (e) {}
  if (stored === "parchment") root.classList.add("parchment");

  function sync(btn) {
    var on = root.classList.contains("parchment");
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.textContent = on ? "Dark page" : "Parchment page";
  }

  document.addEventListener("DOMContentLoaded", function () {
    var buttons = document.querySelectorAll("[data-theme-toggle]");
    for (var i = 0; i < buttons.length; i++) {
      (function (btn) {
        btn.hidden = false;
        sync(btn);
        btn.addEventListener("click", function () {
          var on = root.classList.toggle("parchment");
          try { localStorage.setItem(KEY, on ? "parchment" : "dark"); } catch (e) {}
          for (var j = 0; j < buttons.length; j++) sync(buttons[j]);
        });
      })(buttons[i]);
    }
  });
})();
