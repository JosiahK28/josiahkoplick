/* Latest essays, read from /writing/latest.json (built by tools/build.py).
   If it is empty or fails, the section stays hidden and the page is unchanged. */
(function () {
  var section = document.getElementById("latest");
  var list = document.getElementById("essays");
  if (!section || !list || !window.fetch) return;

  var fmt = new Intl.DateTimeFormat("en-AU", { day: "numeric", month: "short", year: "numeric" });

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }

  function safe(url) {
    return typeof url === "string" && (/^\/(?!\/)/.test(url) || url.indexOf("https://josiahkoplick.com/") === 0);
  }

  fetch("/writing/latest.json", { headers: { accept: "application/json" } })
    .then(function (r) { return r.ok ? r.json() : { posts: [] }; })
    .then(function (data) {
      var posts = (data && data.posts) || [];
      if (!posts.length) return;
      /* Same rows as the Writing page: date in the margin, title, a dotted leader to the length,
         then the subtitle and the opening words. */
      posts.forEach(function (p) {
        if (!safe(p.url)) return;
        var li = el("li");
        var a = el("a", "row");
        a.href = p.url;
        var d = new Date(p.date);
        var t = el("time", "r-date", isNaN(d) ? "" : fmt.format(d));
        if (!isNaN(d)) t.dateTime = p.date;
        a.appendChild(t);
        var main = el("span", "r-main");
        var line = el("span", "r-line");
        line.appendChild(el("span", "r-title", p.title));
        var dots = el("span", "r-dots");
        dots.setAttribute("aria-hidden", "true");
        line.appendChild(dots);
        if (p.minutes) line.appendChild(el("span", "r-len", p.minutes + " min"));
        main.appendChild(line);
        if (p.subtitle) main.appendChild(el("span", "r-sub", p.subtitle));
        if (p.opening) main.appendChild(el("span", "r-open", p.opening));
        a.appendChild(main);
        li.appendChild(a);
        list.appendChild(li);
      });
      if (list.children.length) section.hidden = false;
    })
    .catch(function () {});
})();
