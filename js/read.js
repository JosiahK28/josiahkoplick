/* Reading pages: the "Copy link" button. Hidden until this script runs. */
(function () {
  var btn = document.querySelector("[data-copy]");
  if (!btn) return;
  var url = btn.getAttribute("data-url") || location.href;
  var field = document.querySelector(".copy-field");
  var status = document.querySelector(".copy-status");
  var label = btn.textContent;
  var timer;
  btn.hidden = false;

  function done(text, copied) {
    if (status) {
      status.textContent = text;
      status.classList.toggle("sr-only", copied); /* the button already says "Copied" */
    }
    btn.textContent = copied ? "Copied" : label;
    clearTimeout(timer);
    timer = setTimeout(function () {
      btn.textContent = label;
      if (status) status.textContent = "";
    }, 3000);
  }

  function fallback() {
    if (!field) { done("Copy the address from the bar", false); return; }
    field.hidden = false;
    field.value = url;
    field.focus();
    field.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) {}
    done(ok ? "Copied" : "Link selected. Copy it", ok);
  }

  btn.addEventListener("click", function () {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(function () { done("Copied", true); }, fallback);
    } else {
      fallback();
    }
  });
})();
