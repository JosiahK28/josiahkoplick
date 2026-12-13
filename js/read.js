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

/* Links between pieces (made by tools/build.py, class "xref"). Clicking one remembers the exact scroll
   position. The page it opens shows "Back to where you were": that goes back in history when the reader
   came straight from there (the browser restores the spot), and otherwise opens the page at the link,
   then restores the remembered position. */
(function () {
  var KEY = "xref-back";
  function load() { try { return JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch (e) { return null; } }

  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest("a.xref");
    if (!a) return;
    try { sessionStorage.setItem(KEY, JSON.stringify({ path: location.pathname, at: a.id, y: window.scrollY })); } catch (e) {}
  });

  /* Arriving back at the link by address (not by history): put the page where it was. */
  var saved = load();
  if (saved && saved.path === location.pathname && location.hash === "#" + saved.at && !location.search) {
    window.addEventListener("load", function () { window.scrollTo(0, saved.y); });
  }

  var q = new URLSearchParams(location.search);
  var from = q.get("from") || "", at = q.get("at") || "";
  if (!/^[a-z0-9-]{1,80}$/.test(from) || !/^xref-\d{1,4}$/.test(at)) return;
  var path = "/writing/" + from + "/";
  var href = path + "#" + at;

  function go(ev) {
    var s = load();
    if (s && s.path === path && s.at === at && history.length > 1) {
      ev.preventDefault();
      history.back();
    }
  }
  function backLink() {
    var a = document.createElement("a");
    a.href = href;
    a.textContent = "← Back to where you were";
    a.addEventListener("click", go);
    return a;
  }

  var top = document.querySelector(".read .topbar .back");
  if (top) { var b = backLink(); b.className = "back"; top.parentNode.replaceChild(b, top); }
  var head = document.querySelector("article header");
  if (head) {
    var p = document.createElement("p");
    p.className = "from-back";
    p.appendChild(backLink());
    head.insertBefore(p, head.firstChild);
  }
  var end = document.querySelector(".endnav");
  if (end) end.insertBefore(backLink(), end.firstChild);
})();
