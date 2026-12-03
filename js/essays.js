/* Latest essays, served by the Worker at /api/essays (newest Substack posts).
   index.html already holds the three current essays as static markup, so the page is complete
   without this script. When the feed answers, it refreshes the hero card, the phone "Latest" line,
   the main button and the two desk items. If anything fails, nothing changes. Text only, no innerHTML. */
(function () {
  if (!window.fetch) return;

  /* Day, month and year in Brisbane time. Month names are fixed here because browsers disagree
     on en-AU September ("Sep" or "Sept"), and the static markup uses "Sep". */
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var parts = new Intl.DateTimeFormat("en-AU", {
    day: "numeric", month: "numeric", year: "numeric", timeZone: "Australia/Brisbane"
  });
  var fmt = {
    format: function (d) {
      var p = {};
      parts.formatToParts(d).forEach(function (x) { p[x.type] = x.value; });
      return p.day + " " + MONTHS[Number(p.month) - 1] + " " + p.year;
    }
  };

  function $(sel, root) { return (root || document).querySelector(sel); }

  function setText(node, text) {
    if (!node) return;
    node.textContent = text || "";
    node.hidden = !text;
  }

  function setTime(node, post) {
    if (!node) return;
    var d = new Date(post.date);
    if (isNaN(d)) return;
    node.textContent = fmt.format(d);
    node.setAttribute("datetime", d.toISOString());
  }

  function setLink(node, url) {
    if (node) node.setAttribute("href", url);
  }

  function isPrecis(post) { return /Précis\s*$/.test(post.title || ""); }

  function fillItem(li, post) {
    var a = $("a.essay", li);
    if (!a) return;
    setLink(a, post.url);
    setTime($("time", a), post);
    setText($(".e-title", a), post.title);
    setText($(".e-sub", a), post.subtitle);
    var wrap = $(".e-date", a);
    if (!wrap) return;
    var kind = $(".e-kind", wrap);
    if (isPrecis(post)) {
      if (!kind) {
        kind = document.createElement("span");
        kind.className = "e-kind";
        wrap.appendChild(kind);
      }
      kind.textContent = " · The short version";
    } else if (kind) {
      wrap.removeChild(kind);
    }
  }

  fetch("/api/essays", { headers: { accept: "application/json" } })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (data) {
      var all = (data && data.posts) || [];
      var posts = [];
      for (var i = 0; i < all.length && posts.length < 3; i++) {
        var p = all[i];
        if (p && p.title && typeof p.url === "string" && /^https:\/\//.test(p.url)) posts.push(p);
      }
      if (!posts.length) return;

      var latest = posts[0];
      var feature = document.getElementById("feature");
      if (feature) {
        setLink(feature, latest.url);
        setTime($("time.f-date", feature), latest);
        setText($(".f-title", feature), latest.title);
        setText($(".f-sub", feature), latest.subtitle);
      }
      setText(document.getElementById("latest-title"), latest.title);
      setLink(document.getElementById("cta-latest"), latest.url);

      var list = document.getElementById("essays-list");
      if (!list) return;
      var items = list.querySelectorAll("li");
      for (var n = 1; n < posts.length; n++) {
        var li = items[n - 1];
        if (!li || $("a.archive", li)) break;
        fillItem(li, posts[n]);
      }
    })
    .catch(function () {});
})();
