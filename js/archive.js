/* Writing page: filter tabs and search.
   Without this script the tabs are jump links and every piece is listed. With it, the tabs filter the list
   and a search box appears. Titles and summaries match at once; the full text (/writing/search.json) is
   fetched the first time someone types, so "Niebuhr" finds the essay that discusses him, with a line of
   context. The choice is kept in the address (#creed, ?q=word) so it survives Back. */
(function () {
  var root = document.querySelector(".archive");
  if (!root) return;

  var tabs = [].slice.call(root.querySelectorAll(".tabs [data-filter]"));
  var groups = [].slice.call(root.querySelectorAll("[data-group]"));
  var items = [].slice.call(root.querySelectorAll("li[data-slug]"));
  var featured = root.querySelector("[data-featured]");
  var begin = root.querySelector("[data-begin]");
  var more = root.querySelector(".more");
  var box = root.querySelector("[data-search]");
  var input = document.getElementById("find");
  var status = root.querySelector(".find-status");
  var none = root.querySelector(".no-match");
  var clear = root.querySelector("[data-clear]");

  var leadLink = featured && featured.querySelector(".lead-title a");
  var leadSlug = leadLink ? leadLink.getAttribute("href").replace(/^\/writing\/|\/$/g, "") : "";
  items.forEach(function (li, i) { li._i = i; li._a = li.querySelector("a.row"); li._href = li._a.getAttribute("href"); });

  var filter = "all";
  var full = null;      /* slug -> full text, once loaded */
  var loading = false;
  var timer;

  if (box) box.hidden = false;

  /* The filters are links without JavaScript (jump links). With it they are toggle buttons. */
  tabs.forEach(function (t) { t.setAttribute("role", "button"); });

  function norm(s) {
    /* Same length as the input, so positions found here also fit the original text. */
    return s.toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/[^\x00-\x7f]/g, function (c) {
      return c.normalize("NFD")[0];
    });
  }

  var WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"];
  function count(n) { return n < WORDS.length ? WORDS[n].toLowerCase() : String(n); }
  function cap(t) { return t.charAt(0).toUpperCase() + t.slice(1); }

  function snippet(all, word) {
    /* Only the paragraph (one line of search.json) that holds the word. */
    var at = norm(all).indexOf(word);
    if (at < 0) return "";
    var from = all.lastIndexOf("\n", at) + 1, to = all.indexOf("\n", at);
    var text = all.slice(from, to < 0 ? all.length : to);
    var i = at - from;
    var start = Math.max(0, text.lastIndexOf(" ", Math.max(0, i - 60)) + 1);
    var end = text.indexOf(" ", Math.min(text.length, i + word.length + 70));
    if (end < 0) end = text.length;
    return (start > 0 ? "\u2026" : "") + text.slice(start, end) + (end < text.length ? "\u2026" : "");
  }

  function mark(el, text, word) {
    el.textContent = "";
    var n = norm(text), at = 0, i;
    while (word && (i = n.indexOf(word, at)) >= 0) {
      el.appendChild(document.createTextNode(text.slice(at, i)));
      var m = document.createElement("mark");
      m.textContent = text.slice(i, i + word.length);
      el.appendChild(m);
      at = i + word.length;
    }
    el.appendChild(document.createTextNode(text.slice(at)));
  }

  function loadFull() {
    if (full || loading || !window.fetch) return;
    loading = true;
    fetch("/writing/search.json", { headers: { accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : []; })
      .then(function (rows) {
        full = {};
        rows.forEach(function (r) { full[r.slug] = r.text; });
        apply();
      })
      .catch(function () { full = {}; });
  }

  function apply() {
    var q = input ? norm(input.value.trim()) : "";
    var words = q.split(/\s+/).filter(Boolean);
    var shown = 0;
    var narrowed = filter !== "all" || words.length > 0;
    var longest = words.length ? words.slice().sort(function (a, b) { return b.length - a.length; })[0] : "";

    items.forEach(function (li) {
      var kindOk = filter === "all" || li.getAttribute("data-kind") === filter;
      var hit = li.querySelector(".e-hit");
      var ok = kindOk, inText = false;
      li._rank = 0;
      if (ok && words.length) {
        var meta = norm(li.getAttribute("data-text") || "");
        var ttl = norm(li.querySelector(".r-title").textContent);
        li._rank = words.every(function (w) { return ttl.indexOf(w) >= 0; }) ? 0 :
          words.every(function (w) { return meta.indexOf(w) >= 0; }) ? 1 : 2;
        var body = full ? norm(full[li.getAttribute("data-slug")] || "") : "";
        ok = words.every(function (w) { return meta.indexOf(w) >= 0 || body.indexOf(w) >= 0; });
        inText = ok && !words.every(function (w) { return meta.indexOf(w) >= 0; });
      }
      li.hidden = !ok;
      /* While the lead is showing (unfiltered, no search) its row below would repeat it. */
      li.classList.toggle("is-lead", !narrowed && li.getAttribute("data-slug") === leadSlug);
      /* A hit in the text opens the essay at the word (browsers that cannot do this ignore it). */
      li._a.setAttribute("href", inText && longest ? li._href + "#:~:text=" + encodeURIComponent(longest) : li._href);
      if (hit) {
        var w = longest;
        var text = inText && full ? snippet(full[li.getAttribute("data-slug")] || "", w) : "";
        hit.hidden = !text;
        if (text) mark(hit, text, w);
      }
      if (ok) shown++;
    });

    /* Title matches first, then summary matches, then words found only in the text; otherwise the usual order. */
    groups.forEach(function (g) {
      var ol = g.querySelector("ol");
      if (!ol) return;
      items.filter(function (li) { return li.parentNode === ol; })
        .sort(function (a, b) { return (a._rank - b._rank) || (a._i - b._i); })
        .forEach(function (li) { ol.appendChild(li); });
    });

    groups.forEach(function (g) {
      g.hidden = !g.querySelector("li[data-slug]:not([hidden])");
    });

    root.classList.toggle("searching", words.length > 0);
    if (featured) featured.hidden = narrowed;
    if (begin) begin.hidden = narrowed;
    if (more) more.hidden = narrowed;
    if (none) none.hidden = shown > 0;

    /* Said as a sentence: "Three pieces mention \u201cdove\u201d." */
    var said = "\u201c" + (input ? input.value.trim() : "") + "\u201d";
    if (status) {
      status.textContent = !words.length || shown === 0 ? "" :
        cap(count(shown)) + (shown === 1 ? " piece mentions " : " pieces mention ") + said +
        (full ? "." : " so far. Still reading the full text\u2026");
    }
    var nothing = root.querySelector("[data-none]");
    if (nothing) nothing.textContent = words.length ? "Nothing here mentions " + said + (full ? "." : " yet.") : "Nothing here.";
    if (words.length) loadFull();
  }

  function setFilter(f, push) {
    filter = f;
    tabs.forEach(function (t) { t.setAttribute("aria-pressed", t.getAttribute("data-filter") === f ? "true" : "false"); });
    apply();
    if (push !== false) save();
  }

  function save() {
    var url = location.pathname;
    var q = input ? input.value.trim() : "";
    if (q) url += "?q=" + encodeURIComponent(q);
    if (filter !== "all") {
      var t = tabs.filter(function (x) { return x.getAttribute("data-filter") === filter; })[0];
      if (t) url += t.getAttribute("href");
    }
    history.replaceState(null, "", url);
  }

  tabs.forEach(function (t) {
    t.addEventListener("click", function (ev) {
      ev.preventDefault();
      setFilter(t.getAttribute("data-filter"));
    });
  });

  if (input) {
    input.addEventListener("input", function () {
      apply();
      clearTimeout(timer);
      timer = setTimeout(save, 400);
    });
    input.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && input.value) { input.value = ""; apply(); save(); }
    });
  }

  if (clear) {
    clear.addEventListener("click", function () {
      if (input) input.value = "";
      setFilter("all");
      if (input) input.focus();
    });
  }

  /* "/" focuses the search box, as on most reading sites, unless the reader is already typing. */
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "/" || !input || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var t = ev.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    ev.preventDefault();
    input.focus();
  });

  /* Restore from the address: #creed opens that tab, ?q= refills the box. */
  var params = new URLSearchParams(location.search);
  if (input && params.get("q")) input.value = params.get("q");
  var fromHash = tabs.filter(function (t) { return t.getAttribute("data-filter") !== "all" && t.getAttribute("href") === location.hash; })[0];
  setFilter(fromHash ? fromHash.getAttribute("data-filter") : "all", false);
  if (fromHash) {
    var finder = root.querySelector(".finder");
    if (finder) finder.scrollIntoView();
  }
})();
