#!/usr/bin/env python3
"""Build the writing section of josiahkoplick.com from markdown essays.

    python3 tools/build.py [--content DIR] [--out DIR] [--base-url URL]

Reads content/essays/*.md (YAML frontmatter + markdown) and writes plain HTML
into the output folder (the repo root by default): writing/, creed/ (only if
content/creed.md exists), about/, subscribe/, feed.xml and sitemap.xml.
Standard library plus `markdown` and `yaml` only. Safe to run again at any time.

Only the whitelisted frontmatter fields below are ever read. Everything else
(note, status, author, tags, project, ...) is ignored and never reaches output.
"""

import argparse
import datetime
import html
import json
import math
import re
import shutil
import sys
import urllib.parse
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import markdown
import yaml

SITE_NAME = "Josiah Koplick"
TAGLINE = "Essays on virtue and politics, and the software built beside them."
WPM = 230
TOC_WORDS = 4000
EMPTY_FEED_STAMP = "2026-01-01T00:00:00Z"
CSS_STYLE_V = "14"
CSS_READ_V = "12"
JS_READ_V = "3"
JS_NAV_V = "2"
JS_ARCHIVE_V = "4"
NAV_JS = "/js/nav.js?v=" + JS_NAV_V
JS_SUB_V = "1"
YEAR_JS = "/js/year.js?v=1"
# Titles never linked on their own (see cross_link).
NOT_LINKED_ALONE = {"thesynthesisoforder"}

GROUPS = (("essay", "Essays"), ("creed", "The Chimera Creed"), ("paper", "Papers"), ("poem", "Poems"))
PAGER_LABEL = {"essay": "More essays", "creed": "More of the Chimera Creed", "paper": "More papers", "poem": "More poems"}
GROUP_KICKER = {"essay": "Essay", "creed": "The Chimera Creed", "paper": "Paper", "poem": "Poem"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

E = html.escape


# ---------- small helpers ----------

def fail(msg):
    print("build.py: " + msg, file=sys.stderr)
    sys.exit(1)


def slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s


def human_date(iso):
    d = datetime.date.fromisoformat(iso)
    return "%d %s %d" % (d.day, MONTHS[d.month - 1], d.year)


def plain(fragment):
    """HTML fragment to plain text."""
    fragment = re.sub(r"<sup[^>]*>.*?</sup>", "", fragment, flags=re.S)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(fragment)).strip()


def truncate(text, limit=400):
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:.-") + "…"


def json_ld(data):
    return json.dumps(data, ensure_ascii=False, indent=2).replace("</", "<\\/")


def norm_title(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())


# ---------- reading the source ----------

def parse_date(value, what, path):
    s = str(value).strip() if value is not None else ""
    try:
        datetime.date.fromisoformat(s)
    except ValueError:
        fail("%s: %s must be YYYY-MM-DD (got %r)" % (path, what, s))
    return s


def split_frontmatter(raw, path):
    m = re.match(r"﻿?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", raw, re.S)
    if not m:
        fail("%s: no YAML frontmatter" % path)
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except (yaml.YAMLError, ValueError) as exc:
        fail("%s: bad frontmatter: %s" % (path, exc))
    if not isinstance(meta, dict):
        fail("%s: frontmatter is not a mapping" % path)
    return meta, raw[m.end():]


def clean_obsidian(text):
    text = re.sub(r"%%.*?%%", "", text, flags=re.S)
    text = re.sub(r"!\[\[[^\]\n]*\]\]", "", text)

    def link(m):
        inner = m.group(1)
        if "|" in inner:
            return inner.split("|", 1)[1].strip()
        target, _, heading = inner.partition("#")
        return (target or heading).strip()

    text = re.sub(r"\[\[([^\]\n]*)\]\]", link, text)

    # Obsidian callouts: "> [!info] Title" becomes a bold title line, and a blank
    # quote line is added so a list directly underneath still renders as a list.
    def callout(m):
        title = m.group(2).strip()
        return m.group(1) + ("**%s**" % title if title else "") + "\n>"

    return re.sub(r"^(>[ \t]*)\[![\w-]+\][+-]?[ \t]*(.*)$", callout, text, flags=re.M)


def new_md():
    return markdown.Markdown(
        extensions=["footnotes", "tables", "toc", "sane_lists"],
        extension_configs={
            "footnotes": {"BACKLINK_TEXT": "&#8617;&#xFE0E;", "BACKLINK_TITLE": "Back to the text"},
            "toc": {"toc_depth": "2-3"},
        },
    )


def label_footnotes(h):
    """Give screen readers context: "Note 52" instead of a bare "52", and a heading over the notes."""
    h = re.sub(r'<a class="footnote-ref" href="#fn:([^"]+)">([^<]+)</a>',
               r'<a class="footnote-ref" href="#fn:\1" aria-label="Note \2">\2</a>', h)
    h = h.replace('<div class="footnote">', '<div class="footnote" role="doc-endnotes" aria-labelledby="notes-h">\n'
                  '<h2 class="sr-only" id="notes-h">Notes</h2>', 1)
    return re.sub(r'(<a class="footnote-backref" href="[^"]+")', r'\1 aria-label="Back to the text"', h)


def wrap_tables(h):
    n = iter(range(1, 1000))
    h = re.sub(r"<table>", lambda m: '<div class="table-wrap" tabindex="0" role="region" aria-label="Table %d, scrolls sideways">\n<table>' % next(n), h)
    h = h.replace("</table>", "</table>\n</div>")
    # Column alignment as classes: the site CSP (style-src 'self') blocks inline styles.
    return re.sub(r' style="text-align: (left|center|right);"', r' class="al-\1"', h)


def tag_callouts(h):
    """A blockquote that opens with a bold title and runs past 60 words is a boxed section, not a quotation:
    class it "callout" so the CSS sets it in roman type (italic at that length is slow to read)."""
    return re.sub(r'<blockquote>(\s*<p>\s*(?:<em>)?<strong>)(.*?)(?=</blockquote>)', lambda m: (
        '<blockquote class="callout">' + m.group(1) + m.group(2)
        if len(plain(m.group(2)).split()) > 60 else m.group(0)), h, flags=re.S)


def load_essay(path):
    raw = path.read_text(encoding="utf-8")
    meta, body = split_frontmatter(raw, path)

    # Whitelist: nothing outside these fields is ever read.
    title = str(meta.get("title") or "").strip()
    if not title:
        fail("%s: title is required" % path)
    if meta.get("date") is None:
        fail("%s: date is required" % path)
    date = parse_date(meta.get("date"), "date", path)
    updated = parse_date(meta["updated"], "updated", path) if meta.get("updated") else ""
    subtitle = str(meta.get("subtitle") or "").strip()
    group = str(meta.get("group") or "essay").strip()
    if group not in GROUP_KICKER:
        fail("%s: group must be essay, creed, paper or poem (got %r)" % (path, group))
    slug = slugify(str(meta.get("slug") or title))[:80].strip("-")
    if not slug:
        fail("%s: cannot make a slug" % path)
    try:
        order = int(meta["order"]) if meta.get("order") is not None else None
    except (TypeError, ValueError):
        fail("%s: order must be a whole number" % path)
    precis_src = str(meta.get("precis") or "").strip()

    body = clean_obsidian(body).strip("\n")

    # A leading horizontal rule (Obsidian habit) would hide the H1 from the check below.
    body = re.sub(r"\A\s*(?:-{3,}|\*{3,}|_{3,})[ \t]*\n+", "", body + "\n").strip("\n")

    # Nor does a closing rule: the page draws its own line under the essay.
    body = re.sub(r"\n+(?:-{3,}|\*{3,}|_{3,})[ \t]*\Z", "", body.rstrip()).strip("\n")

    # A vault "Related Notes" section names private notes. It never publishes.
    body = re.sub(r"^#{1,6}[ \t]+Related Notes[ \t]*\n.*?(?=^#{1,2}[ \t]|\Z)", "", body + "\n",
                  flags=re.S | re.M | re.I).strip("\n")

    # Drop a leading H1 that repeats the title.
    m = re.match(r"\s*#[ \t]+(.+?)[ \t]*#*[ \t]*\n", body + "\n")
    if m and norm_title(m.group(1)) == norm_title(title):
        body = body[m.end():].lstrip("\n")

    # A "## Precis" section at the top of the body.
    m = re.match(r"\s*##[ \t]+Pr[eé]cis[ \t]*\n(.*?)(?=^##[ \t]|\Z)", body + "\n", re.S | re.M | re.I)
    if m:
        section = re.sub(r"\n-{3,}\s*$", "", m.group(1).strip())
        body = body[m.end():].lstrip("\n") if m.end() <= len(body) else ""
        if not precis_src:
            precis_src = section.strip()

    md = new_md()
    body_html = md.convert(body)
    toc_tokens = md.toc_tokens
    body_html = tag_callouts(label_footnotes(wrap_tables(body_html)))
    h2s = [(t["id"], t["name"]) for t in toc_tokens if t["level"] == 2]
    # The page title is the only <h1>. A body that uses "#" headings (Parts) moves every heading down one
    # level; the contents list keeps listing the body's "##" sections, which are now <h3>.
    if re.search(r"<h1[ >]", body_html):
        body_html = re.sub(r"<(/?)h([1-5])([ >])", lambda m: "<%sh%d%s" % (m.group(1), int(m.group(2)) + 1, m.group(3)), body_html)
        h2s = [(i, plain(n)) for i, n in re.findall(r'<h3 id="([^"]+)">(.*?)</h3>', body_html, re.S)]

    precis_html = new_md().convert(precis_src) if precis_src else ""

    text = plain(re.sub(r'<div class="footnote">.*', "", body_html, flags=re.S))
    words = len(text.split())

    summary = str(meta.get("summary") or "").strip()
    if summary:
        excerpt = summary  # a one-line description written for lists and link previews
    elif precis_src:
        excerpt = plain(precis_html)
    else:
        # First real paragraph: skip short lines such as a byline or a pillar's numbered name.
        # A line break inside a paragraph is a verse line: quote it the usual way, with a slash.
        paras = [plain(re.sub(r"\s*<br\s*/?>\s*", " / ", x)) for x in re.findall(r"<p>(.*?)</p>", body_html, re.S)]
        excerpt = next((x for x in paras if len(x.split()) >= 12), paras[0] if paras else "")
    excerpt = truncate(excerpt)

    return {
        "slug": slug, "title": title, "subtitle": subtitle, "date": date, "updated": updated,
        "group": group, "order": order, "precis_html": precis_html, "body_html": body_html,
        "h2s": h2s, "words": words, "excerpt": excerpt, "src": path.name,
    }


CANON_RE = re.compile(r'\A\s*<p>([IVXLC]+)\.\s+([^<]{2,80})</p>\s*<p>(.*?)</p>', re.S)


def set_canon(e):
    """A Creed pillar opens with its numbered name ("IV. Discerning Loyalty") and then the canonical article.
    Set the article as what it is: the Creed's own text, quoted, under a small caption. The words are unchanged;
    the numbered name, which repeats the page title, becomes the caption."""
    if e["group"] != "creed":
        return
    m = CANON_RE.match(e["body_html"])
    if not m or norm_title(m.group(2)) != norm_title(pillar_name(e["title"])):
        return
    e["body_html"] = (
        '<figure class="canon">\n<figcaption>The article &middot; %s</figcaption>\n'
        '<blockquote>\n<p>%s</p>\n</blockquote>\n</figure>' % (m.group(1), m.group(3))
        + e["body_html"][m.end():])


def set_opening(e):
    """Essays and papers open on a gold initial, as a printed book does: the first paragraph of the text
    proper (not an epigraph, a quote or a short line) of 12 words or more that starts with a letter."""
    if e["group"] not in ("essay", "paper"):
        return
    h = e["body_html"]
    # Only paragraphs that sit directly in the body: skip blockquotes, lists, tables and notes.
    depth = 0
    for m in re.finditer(r"<(/?)(blockquote|ul|ol|table|div|figure)\b[^>]*>|<p>(.*?)</p>", h, re.S):
        if m.group(2):
            depth += -1 if m.group(1) else 1
            continue
        if depth == 0 and len(plain(m.group(3)).split()) >= 12 and re.match(r"[A-Za-z]", m.group(3)):
            e["body_html"] = h[:m.start()] + '<p class="opening">' + h[m.start() + 3:]
            return


def cross_link(essays):
    """Link the site's own pieces where a text names them: an italic title (*The Absurdity of Life*) or a
    pillar named in bold at the start of a list item (**Discerning Loyalty.**). The vault text stays plain;
    links are made here. Each link carries ?from=<page>&at=<link id> so the page it opens can offer a way
    back to the exact spot (js/read.js). Headings and existing links are left alone."""
    names = {}
    for e in essays:
        # A piece is matched by its title, its subtitle, or both joined. A title that also names an
        # older work not on this site is matched only in full: "The Synthesis of Order" alone means
        # the July 2026 essay, not "The Synthesis of Order: The Serpent and the Dove".
        ns = [e["subtitle"], "%s: %s" % (e["title"], e["subtitle"])] if e["subtitle"] else []
        if norm_title(e["title"]) not in NOT_LINKED_ALONE:
            ns.append(e["title"])
        for n in ns:
            names[norm_title(n)] = e
        if e["group"] == "creed":
            names[norm_title(pillar_name(e["title"]))] = e

    for src in essays:
        count = [0]

        def link(target, inner):
            count[0] += 1
            xid = "xref-%d" % count[0]
            return '<a class="xref" id="%s" href="/writing/%s/?from=%s&amp;at=%s">%s</a>' % (
                xid, target["slug"], src["slug"], xid, inner)

        def em(m):
            t = names.get(norm_title(plain(m.group(1))))
            return link(t, m.group(0)) if t and t is not src else m.group(0)

        def pillar(m):
            t = names.get(norm_title(m.group(3)))
            if not t or t is src or t["group"] != "creed":
                return m.group(0)
            return "%s<strong>%s%s</strong>" % (m.group(1), link(t, m.group(3)), m.group(4))

        parts = re.split(r"(<a\b.*?</a>|<h[1-6]\b.*?</h[1-6]>)", src["body_html"], flags=re.S)
        for i in range(0, len(parts), 2):
            p = re.sub(r"(<li>\s*(?:<p>)?\s*)(<strong>)([^<]{3,80}?)([.:]?)</strong>", pillar, parts[i])
            parts[i] = re.sub(r"<em>([^<]{3,120})</em>", em, p)
        src["body_html"] = "".join(parts)


# ---------- page shell ----------

# Said under every signup form, so nobody waits for an essay without knowing to confirm first.
SIGNUP_NOTE = ("First you get an email from Josiah Koplick asking you to confirm. Click the link in it to finish. "
               "Unsubscribe any time.")

# The piece a new reader should start with; it hands on to the Creed's first pillar.
START_SLUG = "the-serpent-and-the-dove"


def signup_form(uid, source, note=True):
    return (
        '<form class="signup" action="/api/subscribe" method="post">\n'
        '  <label for="signup-email-%s">Your email address</label>\n'
        '  <input id="signup-email-%s" type="email" name="email" required autocomplete="email" inputmode="email">\n'
        '  <input type="text" name="website" tabindex="-1" autocomplete="off" class="hp" aria-hidden="true">\n'
        '  <input type="hidden" name="source" value="%s">\n'
        '  <button type="submit">Subscribe</button>\n'
        '%s</form>' % (uid, uid, E(source, quote=True),
                       '  <p class="signup-note">%s</p>\n' % SIGNUP_NOTE if note else "")
    )


def shell(base, *, title, desc, path, main, og_type="website", noindex=False,
          ld=None, scripts=(), skip_target="main", body_class="read", current="",
          back=("/", SITE_NAME), progress=False, draft_comment=""):
    url = base + path
    og_desc = E(desc, quote=True)
    t = E(title, quote=True)
    ld_html = ""
    if ld:
        ld_html = '<script type="application/ld+json">\n%s\n</script>\n' % json_ld(ld)
    js = "".join('<script src="%s"></script>\n' % s for s in tuple(scripts) + (NAV_JS,))
    # Site links for the top bar and the footer. The current page is marked, not linked away from.
    def links(items):
        return "".join('<a href="%s"%s>%s</a>' % (h, ' aria-current="page"' if h == current else "", E(n))
                       for h, n in items)
    # The top bar leaves out the page you are on, so it fits on a phone; the footer keeps every link.
    def top_links(items):
        return links(tuple(i for i in items if i[0] != current))
    nav_items = (("/writing/", "Writing"), ("/about/", "About"), ("/subscribe/", "Subscribe"))
    if back[0] != "/":
        nav_items = (("/", "Home"), ("/about/", "About"), ("/subscribe/", "Subscribe"))
    rule = ('<span class="rule" aria-hidden="true"><span class="rule-fill"></span></span>' if progress
            else '<span class="rule" aria-hidden="true"></span>')
    robots = '<meta name="robots" content="noindex">\n' if noindex else ""
    return """<!DOCTYPE html>
<html lang="en-AU">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{t}</title>
<meta name="description" content="{desc}">
{robots}<link rel="canonical" href="{url}">
<meta name="theme-color" content="#100e0b">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<meta property="og:site_name" content="{site}">
<meta property="og:image" content="{base}/og.png">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{base}/og.png">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="alternate" type="application/atom+xml" title="{site}" href="/feed.xml">
<link rel="preload" href="/fonts/fraunces-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/source-serif-4-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/css/style.css?v={sv}">
<link rel="stylesheet" href="/css/read.css?v={rv}">
{ld}</head>
<body class="{bc}">
{draft}<a class="skip" href="#{skip}">Skip to the text</a>

<div class="frame" aria-hidden="true">
  <span class="corner tl"></span><span class="corner tr"></span>
  <span class="corner bl"></span><span class="corner br"></span>
</div>

<div class="stage">
  <header class="topbar">
    <a class="back" href="{bh}">&larr; {bt}</a>
    {rule}
    <nav class="site-nav" aria-label="Site">{nav}</nav>
  </header>

{main}

  <footer class="foot">
    <span>&copy; <span id="year">2026</span> Josiah Noel Koplick</span>
    <span class="foot-mark" aria-hidden="true">&#10022;</span>
    <nav class="foot-nav" aria-label="Footer">{fnav}</nav>
  </footer>
</div>

{js}</body>
</html>
""".format(t=t, desc=og_desc, robots=robots, url=url, og_type=og_type, site=SITE_NAME, base=base,
           sv=CSS_STYLE_V, rv=CSS_READ_V, ld=ld_html, bc=body_class, draft=draft_comment, skip=skip_target,
           main=main, js=js, bh=back[0], bt=E(back[1]), rule=rule, nav=top_links(nav_items),
           fnav=links((("/writing/", "Writing"), ("/about/", "About"), ("/subscribe/", "Subscribe"),
                        ("/feed.xml", "RSS feed"))))


def meta_list(e):
    items = ['<li><time datetime="%s">%s</time></li>' % (e["date"], human_date(e["date"]))]
    items.append("<li>%d min read</li>" % max(1, math.ceil(e["words"] / WPM)))
    if e["updated"]:
        items.append('<li>Updated <time datetime="%s">%s</time></li>' % (e["updated"], human_date(e["updated"])))
    return '<ul class="meta">' + "".join(items) + "</ul>"


# ---------- page builders ----------

def essay_page(base, e, prev_e, next_e, start=None, first_pillar=None):
    path = "/writing/%s/" % e["slug"]
    url = base + path
    pieces = ['<main class="read-wrap" id="main">\n<article>\n<header>']
    place = ""
    if e["group"] == "creed" and e["order"]:
        place = ' <span class="kicker-n">&middot; %s of VII</span>' % ROMAN[e["order"]]
    pieces.append('<p class="kicker"><a href="/writing/#%s">%s</a>%s</p>' % (GROUP_ID[e["group"]], E(GROUP_KICKER[e["group"]]), place))
    pieces.append("<h1>%s</h1>" % E(e["title"]))
    if e["subtitle"]:
        pieces.append('<p class="subtitle">%s</p>' % E(e["subtitle"]))
    pieces.append(meta_list(e))
    # Each pillar points back to the essay that makes the whole case.
    if e["group"] == "creed" and start:
        pieces.append('<p class="series-note">Part of the Chimera Creed. The full case is in '
                      '<a href="/writing/%s/"><em>%s</em></a>.</p>' % (start["slug"], E(start["subtitle"] or start["title"])))
    pieces.append('<hr class="head-rule">\n</header>')

    if e["precis_html"]:
        noun = "paper" if e["group"] == "paper" else "essay"
        pieces.append(
            '<aside class="precis" aria-labelledby="precis-h">\n<p class="label" id="precis-h">Pr&eacute;cis</p>\n'
            '<div class="precis-body">%s</div>\n<a class="precis-jump" href="#essay-body">Read the full %s &darr;</a>\n</aside>'
            % (e["precis_html"], noun))

    if e["words"] > TOC_WORDS and len(e["h2s"]) >= 2:
        lis = "".join('<li><a href="#%s">%s</a></li>' % (E(i, quote=True), E(n)) for i, n in e["h2s"])
        # When most headings carry their own number ("IV. The Spectrum", "2. Method"), add no second numeral.
        own = sum(1 for _, n in e["h2s"] if re.match(r"(?:[IVXLC]+|\d+)[.):]\s", n))
        numbered = own * 3 >= len(e["h2s"]) * 2
        pieces.append('<nav class="toc%s" aria-label="Contents">\n<p class="label">Contents</p>\n<ol>%s</ol>\n</nav>'
                      % (" numbered" if numbered else "", lis))

    pieces.append('<div class="prose" id="essay-body">\n%s\n</div>' % e["body_html"])
    pieces.append(AUTHOR_NOTE + "\n</article>")

    # The starting essay hands the reader on to the Creed, one pillar at a time.
    if e["slug"] == START_SLUG and first_pillar:
        pieces.append(
            '<nav class="where-next" aria-labelledby="next-h">\n<h2 class="label" id="next-h">Where next</h2>\n'
            '<p>The seven pillars of the Chimera Creed, one at a time.</p>\n'
            '<a href="/writing/%s/">Start with Pillar I: %s <i aria-hidden="true">&rarr;</i></a>\n</nav>'
            % (first_pillar["slug"], E(pillar_name(first_pillar["title"]))))

    share = "https://x.com/intent/post?url=%s&text=%s" % (
        urllib.parse.quote(url, safe=""), urllib.parse.quote(e["title"], safe=""))
    uid = "essay"
    pieces.append(
        '<section class="endmatter" aria-labelledby="end-h">\n'
        '<h2 class="label" id="end-h">New essays by email</h2>\n'
        '<p class="intro">An email when a new essay goes up, and nothing else.</p>\n'
        + signup_form(uid, path) + '\n'
        '<div class="actions">\n'
        '<button type="button" class="btn" data-copy data-url="%s" hidden>Copy the link</button>\n'
        '<input class="copy-field" type="text" readonly aria-label="Link to this essay" hidden>\n'
        '<span class="copy-status" role="status" aria-live="polite"></span>\n'
        '<a class="share" href="%s" rel="noopener noreferrer" target="_blank">Share on X</a>\n'
        '</div>\n</section>' % (E(url, quote=True), E(share, quote=True)))

    if prev_e or next_e:
        p = ['<nav class="pager" aria-label="%s">' % PAGER_LABEL[e["group"]]]
        if prev_e:
            p.append('<a class="prev" href="/writing/%s/" rel="prev"><span class="dir">&larr; Previous</span><span class="t">%s</span></a>'
                     % (prev_e["slug"], E(prev_e["title"])))
        if next_e:
            p.append('<a class="next" href="/writing/%s/" rel="next"><span class="dir">Next &rarr;</span><span class="t">%s</span></a>'
                     % (next_e["slug"], E(next_e["title"])))
        if e["group"] == "creed":
            p.append('<a class="pager-all" href="/writing/#creed">All seven pillars</a>')
        p.append("</nav>")
        pieces.append("\n".join(p))
    pieces.append('<nav class="endnav" aria-label="Leave this essay">\n'
                  '<a href="/writing/">&larr; All writing</a>\n<a href="#top">Back to top &uarr;</a>\n</nav>')
    pieces.append("</main>")

    ld = {
        "@context": "https://schema.org", "@type": "Article",
        "headline": e["title"], "description": e["excerpt"],
        "datePublished": e["date"], "dateModified": e["updated"] or e["date"],
        "mainEntityOfPage": url, "url": url, "image": base + "/og.png", "inLanguage": "en-AU",
        "author": {"@type": "Person", "name": "Josiah Koplick", "url": "https://josiahkoplick.com/"},
    }
    return shell(base, title="%s — %s" % (e["title"], SITE_NAME), desc=e["excerpt"] or TAGLINE,
                 path=path, main="\n".join(pieces), og_type="article", ld=ld, scripts=(YEAR_JS, "/js/read.js?v=" + JS_READ_V),
                 back=("/writing/", "All writing"), progress=True, body_class="read essay-page")


def minutes(e):
    return max(1, math.ceil(e["words"] / WPM))


def short_date(iso):
    d = datetime.date.fromisoformat(iso)
    return "%d %s %d" % (d.day, MONTHS[d.month - 1][:3], d.year)


def pillar_name(title):
    """"Chimera Creed IV: Discerning Loyalty" -> "Discerning Loyalty" (the card shows the numeral)."""
    return re.sub(r"^(?:The\s+)?Chimera Creed\s+[IVXLC]+\s*[:.\u2014-]\s*", "", title).strip() or title


def search_text(e):
    return " ".join(x for x in (e["title"], e["subtitle"], e["excerpt"]) if x).lower()


def first_line(e):
    """The opening words, shown under the title. Skipped when it only repeats the subtitle."""
    x = e["excerpt"]
    return "" if norm_title(x) == norm_title(e["subtitle"]) else x


def row_li(e, num=""):
    """One line of the contents: date in the margin (or the pillar's numeral), the title with a dotted
    leader to its length, then the subtitle and the opening words."""
    margin = ('<span class="r-num" aria-hidden="true">%s</span>' % num if num else
              '<time class="r-date" datetime="%s">%s</time>' % (e["date"], short_date(e["date"])))
    name = pillar_name(e["title"]) if num else e["title"]
    sr = '<span class="sr-only">Pillar %s: </span>' % num if num else ""
    sub = '<span class="r-sub">%s</span>' % E(e["subtitle"]) if e["subtitle"] and not num else ""
    opening = first_line(e) if not num else ""
    opening = '<span class="r-open">%s</span>' % E(opening) if opening else ""
    return ('<li data-kind="%s" data-slug="%s" data-text="%s"><a class="row%s" href="/writing/%s/">%s'
            '<span class="r-main"><span class="r-line"><span class="r-title">%s%s</span>'
            '<span class="r-dots" aria-hidden="true"></span><span class="r-len">%d min</span></span>'
            '%s%s<span class="e-hit" hidden></span></span></a></li>'
            % (e["group"], e["slug"], E(search_text(e), quote=True), " pillar-row" if num else "", e["slug"], margin,
               sr, E(name), minutes(e), sub, opening))


ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]
GROUP_ID = {"essay": "essays", "creed": "creed", "paper": "papers", "poem": "poems"}


def sorted_group(essays, g):
    items = [e for e in essays if e["group"] == g]
    if g == "creed":
        return sorted(items, key=lambda e: (e["order"] if e["order"] is not None else 999, e["date"], e["title"]))
    return sorted(items, key=lambda e: (e["date"], e["title"]), reverse=True)


def archive_page(base, essays, has_creed):
    if not essays:
        main = (
            '<main class="read-wrap empty" id="main">\n<header>\n<p class="kicker">Writing</p>\n'
            '<h1 class="hero"><span class="line one">Nothing forged</span> <span class="line two"><span class="molten">here yet.</span></span></h1>\n'
            '<p class="lede">The first essay is still being written. Leave your email and you will get a note when it goes up.</p>\n'
            '</header>\n<section class="signup-box" aria-labelledby="empty-h">\n'
            '<h2 class="label" id="empty-h">New essays by email</h2>\n' + signup_form("archive", "/writing/") + '\n</section>\n</main>')
    else:
        groups = [(g, label, sorted_group(essays, g)) for g, label in GROUPS]
        groups = [x for x in groups if x[2]]
        parts = ['<main class="read-wrap archive" id="main">\n<header class="archive-head">\n<p class="kicker">Writing</p>\n'
                 '<h1 class="hero"><span class="line one">From the</span> <span class="line two"><span class="molten">desk.</span></span></h1>\n'
                 '<p class="lede">%s</p>\n</header>' % E(TAGLINE)]

        # The finder reads as a line of text: the kinds of writing, then "Find a word". Without JavaScript
        # the kinds are jump links and there is no search box; js/archive.js makes them filters.
        tabs = ['<a href="#%s" data-filter="all">Everything</a>' % GROUP_ID[groups[0][0]]]
        for g, label, items in groups:
            tabs.append('<a href="#%s" data-filter="%s">%s<span class="n">%d</span></a>'
                        % (GROUP_ID[g], g, E(label), len(items)))
        parts.append(
            '<div class="finder" role="search" aria-label="Find writing">\n'
            '<nav class="tabs" aria-label="Kinds of writing">%s</nav>\n'
            '<div class="search" data-search hidden>\n'
            '<label for="find">Find a word</label>\n'
            '<input id="find" type="search" autocomplete="off" spellcheck="false" enterkeyhint="search" '
            'aria-controls="main" placeholder="Try &ldquo;Niebuhr&rdquo;">\n'
            '</div>\n'
            '<p class="find-status" role="status" aria-live="polite"></p>\n'
            '</div>' % "".join(tabs))

        newest = max(essays, key=lambda e: (e["date"], e["title"]))
        opening = first_line(newest)
        parts.append(
            '<section class="lead" aria-labelledby="lead-h" data-featured>\n'
            '<p class="lead-when">Newest &middot; <time datetime="%s">%s</time> &middot; %d minutes</p>\n'
            '<h2 class="lead-title" id="lead-h"><a href="/writing/%s/">%s</a></h2>\n%s%s</section>'
            % (newest["date"], human_date(newest["date"]), minutes(newest), newest["slug"], E(newest["title"]),
               '<p class="lead-sub">%s</p>\n' % E(newest["subtitle"]) if newest["subtitle"] else "",
               '<p class="lead-open">%s</p>\n' % E(opening) if opening else ""))

        for g, label, items in groups:
            if g == "creed":
                lis = "\n".join(row_li(e, ROMAN[e["order"] if e["order"] and e["order"] < len(ROMAN) else i + 1])
                                for i, e in enumerate(items))
            else:
                lis = "\n".join(row_li(e) for e in items)
            parts.append(
                '<section class="group group-%s" id="%s" data-group="%s" aria-labelledby="g-%s">\n'
                '<h2 class="part" id="g-%s">%s</h2>\n<ol class="contents">\n%s\n</ol>\n</section>'
                % (g, GROUP_ID[g], g, g, g, E(label), lis))
        if has_creed:
            parts.append('<p class="more"><a href="/creed/">Read the Chimera Creed in full &rarr;</a></p>')
        parts.append('<p class="no-match" hidden><span data-none></span> <button type="button" data-clear>Show everything.</button></p>')
        parts.append('<section class="signup-box" aria-labelledby="arch-h">\n<h2 class="label" id="arch-h">New essays by email</h2>\n'
                     + signup_form("archive", "/writing/") + '\n</section>\n</main>')
        main = "\n".join(parts)
    return shell(base, title="Writing — %s" % SITE_NAME,
                 desc="Essays by Josiah Koplick. " + TAGLINE, path="/writing/", main=main,
                 scripts=(YEAR_JS, "/js/archive.js?v=" + JS_ARCHIVE_V), current="/writing/")


def creed_page(base, creed, essays):
    meta, body = split_frontmatter(creed.read_text(encoding="utf-8"), creed)
    title = str(meta.get("title") or "The Chimera Creed").strip()
    subtitle = str(meta.get("subtitle") or "").strip()
    body = clean_obsidian(body).strip("\n")
    chunks = re.split(r"^##[ \t]+", body, flags=re.M)
    intro, pillars = chunks[0].strip(), chunks[1:]
    by_order = {e["order"]: e for e in essays if e["group"] == "creed" and e["order"] is not None}
    lis = []
    for n, chunk in enumerate(pillars, 1):
        name, _, text = chunk.partition("\n")
        text_html = new_md().convert(text.strip())
        link = ""
        if n in by_order:
            link = '<p class="pillar-link"><a href="/writing/%s/">Read the essay &rarr;</a></p>' % by_order[n]["slug"]
        lis.append('<li class="pillar"><h2>%s</h2>\n%s\n%s</li>' % (E(name.strip()), text_html, link))
    parts = ['<main class="read-wrap" id="main">\n<header>\n<p class="kicker">Creed</p>\n<h1>%s</h1>' % E(title)]
    if subtitle:
        parts.append('<p class="subtitle">%s</p>' % E(subtitle))
    parts.append('<hr class="head-rule">\n</header>')
    if intro:
        parts.append('<div class="prose">\n%s\n</div>' % new_md().convert(intro))
    parts.append('<ol class="pillars prose">\n%s\n</ol>' % "\n".join(lis))
    parts.append("</main>")
    desc = truncate(plain(new_md().convert(intro))) if intro else "The %s, by Josiah Koplick." % title
    return shell(base, title="%s — %s" % (title, SITE_NAME), desc=desc, path="/creed/",
                 main="\n".join(parts), scripts=(YEAR_JS,))


ABOUT_LINKS = [
    ("Writing", "/writing/", "josiahkoplick.com"),
    ("Daybook", "https://josiahk28.github.io/daybook-releases/", "Site"),
    ("X", "https://x.com/EchelonsJK", "@EchelonsJK"),
    ("Instagram", "https://www.instagram.com/s1ah_28/", "@s1ah_28"),
    ("GitHub", "https://github.com/JosiahK28", "JosiahK28"),
]


# About page body. Josiah's approved text (2026-12-07), opened with the introduction from The Hidden Forge's home
# page (moved here 2026-12-08 when the Forge was folded into this site). Edit here, then rebuild.
ABOUT_MOTTO = "Character is not declared. It is built."
ABOUT_PARAS = [
    "In 2026 I lost most of what I\u2019d spent years building \u2014 the relationships, the independence, the sense that "
    "I had things under control \u2014 and had to start over with less than I began with.",
    "The Hybrid Right is the name for what came out of it: unflinching realism about power and incentives, "
    "hard-earned pragmatism about male purpose, national populism that puts actual citizens first, and biblical "
    "truth as the only foundation that has ever produced enduring civilizations. Not a party. Not a meme. "
    "A synthesis, tested against an actual life.",
    "I write from Brisbane on virtue, faith and politics. The ground is Christian natural law.",
    "Most of what I write comes back to one question: how a man governs himself when the world around him will not. "
    "My answer is the Chimera Creed, seven pillars, from the Sovereignty of Christ to the Vocation of Renewal.",
    "I write essays to test it, and papers when the essays need evidence.",
    "Beside the writing, I build software: Daybook, an Android app for sleep, spending and habits, and the tools I write with.",
    "Everything here is argued, not announced. If I am wrong, tell me on X.",
]
# Under every piece: who wrote it, in his own approved words (the About page), and where to answer him.
AUTHOR_NOTE = (
    '<footer class="author" aria-label="About the author">\n'
    '<svg class="author-seal" viewBox="0 0 200 200" aria-hidden="true" focusable="false">'
    '<circle cx="100" cy="100" r="97"/><circle cx="100" cy="100" r="64"/>'
    '<text x="100" y="100">JK</text></svg>\n'
    '<div class="author-text">\n<p class="author-name"><a href="/about/">Josiah <em>Koplick</em></a></p>\n'
    '<p>%s %s</p>\n</div>\n</footer>' % (
        E(ABOUT_PARAS[2]),
        E(ABOUT_PARAS[-1]).replace("tell me on X.", '<a href="https://x.com/EchelonsJK" rel="noopener noreferrer">'
                                   'tell me on X</a>.')))
ABOUT_HTML = ('<p class="motto">%s</p>\n' % E(ABOUT_MOTTO)) + "\n".join("<p>%s</p>" % E(p) for p in ABOUT_PARAS)


def about_page(base):
    lis = "\n".join('<li><a href="%s">%s<span class="where">%s</span></a></li>' % (E(h, quote=True), E(n), E(w))
                    for n, h, w in ABOUT_LINKS)
    main = (
        '<main class="read-wrap about" id="main">\n<header>\n<p class="kicker">About</p>\n'
        '<h1 class="hero"><span class="line one">Josiah</span> <span class="line two"><span class="molten">Koplick</span></span></h1>\n'
        '<p class="lede">%s</p>\n</header>\n<div class="head-rule" role="presentation"></div>\n'
        '<div class="prose">\n%s\n</div>\n'
        '<ol class="links" aria-label="Elsewhere">\n%s\n</ol>\n</main>' % (E(TAGLINE), ABOUT_HTML, lis))
    ld = {
        "@context": "https://schema.org", "@type": "Person", "name": "Josiah Koplick",
        "url": "https://josiahkoplick.com/", "description": TAGLINE,
        "address": {"@type": "PostalAddress", "addressLocality": "Brisbane", "addressCountry": "AU"},
        "sameAs": [h for n, h, w in ABOUT_LINKS if h.startswith("https://")],
    }
    return shell(base, title="About — %s" % SITE_NAME, desc=TAGLINE, path="/about/", main=main, ld=ld,
                 scripts=(YEAR_JS,), current="/about/")


def subscribe_page(base):
    statuses = [
        ("check", "Check your email to confirm."),
        ("confirmed", "You're on the list."),
        ("invalid", "That link did not work, or it has expired. Sign up again below and use the link in the newest email."),
        ("left", "You're unsubscribed. No more email."),
        ("error", "Something went wrong. Try again in a minute."),
    ]
    st = "\n".join('<p class="status" data-status="%s" role="status" hidden>%s</p>' % (k, E(v)) for k, v in statuses)
    main = (
        '<main class="read-wrap subscribe" id="main">\n<header>\n<p class="kicker">Subscribe</p>\n'
        '<h1>New essays, by email</h1>\n'
        '<p class="subtitle">One email when a new essay goes up. Nothing else.</p>\n'
        '<hr class="head-rule">\n</header>\n'
        + st + '\n'
        '<div class="signup-box" data-signup>\n' + signup_form("subscribe", "/subscribe/") + '\n</div>\n'
        '<form class="signup unsub" action="/api/unsubscribe" method="post" data-leave hidden>\n'
        '  <p class="prose">Press the button to leave the list.</p>\n'
        '  <input type="hidden" name="t" value="">\n'
        '  <button type="submit">Unsubscribe</button>\n'
        '</form>\n'
        '<p class="signup-note" data-neutral>Already signed up? Check your email for a confirmation link. '
        'To leave the list, use the unsubscribe link at the bottom of any email.</p>\n'
        '<noscript><p class="signup-note">JavaScript is off, so this page cannot show the result of your last step. '
        'If you just signed up, check your email for the confirmation link.</p></noscript>\n'
        '</main>')
    return shell(base, title="Subscribe — %s" % SITE_NAME,
                 desc="Get an email when a new essay goes up. Nothing else. Unsubscribe any time.",
                 path="/subscribe/", main=main, scripts=(YEAR_JS, "/js/subscribe.js?v=" + JS_SUB_V),
                 current="/subscribe/")


# ---------- the home page's Creed ----------

HOME_CREED_RE = re.compile(r"(<!-- creed:start[^>]*-->\n).*?(\s*<!-- creed:end -->)", re.S)


def home_creed(pillars):
    """The seven pillars on the home page, set like the Writing page's Creed. Written into index.html between
    the creed:start and creed:end markers; without pillars the block is empty and nothing shows."""
    if not pillars:
        return ""
    rows = "\n".join(row_li(e, ROMAN[e["order"] if e["order"] and e["order"] < len(ROMAN) else i + 1])
                     for i, e in enumerate(pillars))
    question = ABOUT_PARAS[3].split(". ")[0] + "."  # "Most of what I write comes back to one question: ..."
    return ('<section class="home-part home-creed" aria-labelledby="creed-h">\n'
            '<h2 class="part" id="creed-h">The Chimera Creed</h2>\n'
            '<p class="intro">%s</p>\n<ol class="contents">\n%s\n</ol>\n</section>' % (E(question), rows))


def write_home_creed(out, pillars):
    home = out / "index.html"
    if not home.is_file():
        return
    text = home.read_text(encoding="utf-8")
    if not HOME_CREED_RE.search(text):
        fail("index.html: creed:start / creed:end markers are missing")
    new = HOME_CREED_RE.sub(lambda m: m.group(1) + home_creed(pillars) + m.group(2), text, count=1)
    if new != text:
        home.write_text(new, encoding="utf-8")


# ---------- feeds and indexes ----------

def feed_xml(base, essays):
    ordered = sorted(essays, key=lambda e: (e["updated"] or e["date"], e["title"]), reverse=True)
    stamp = (ordered[0]["updated"] or ordered[0]["date"]) + "T00:00:00Z" if ordered else EMPTY_FEED_STAMP
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en-AU">',
           "  <title>%s</title>" % xml_escape(SITE_NAME),
           "  <subtitle>%s</subtitle>" % xml_escape(TAGLINE),
           '  <link rel="self" type="application/atom+xml" href="%s/feed.xml"/>' % base,
           '  <link rel="alternate" type="text/html" href="%s/writing/"/>' % base,
           "  <id>%s/</id>" % base,
           "  <updated>%s</updated>" % stamp,
           "  <author><name>Josiah Koplick</name><uri>https://josiahkoplick.com/</uri></author>"]
    for e in ordered:
        url = "%s/writing/%s/" % (base, e["slug"])
        out += ["  <entry>",
                "    <title>%s</title>" % xml_escape(e["title"]),
                '    <link rel="alternate" type="text/html" href="%s"/>' % xml_escape(url),
                "    <id>%s</id>" % xml_escape(url),
                "    <published>%sT00:00:00Z</published>" % e["date"],
                "    <updated>%sT00:00:00Z</updated>" % (e["updated"] or e["date"]),
                '    <summary type="text">%s</summary>' % xml_escape(e["excerpt"] or e["subtitle"] or e["title"]),
                "  </entry>"]
    out.append("</feed>")
    return "\n".join(out) + "\n"


def sitemap_xml(base, essays, has_creed):
    urls = [("/", None), ("/writing/", None), ("/about/", None), ("/subscribe/", None)]
    if has_creed:
        urls.append(("/creed/", None))
    for e in sorted(essays, key=lambda e: e["date"], reverse=True):
        urls.append(("/writing/%s/" % e["slug"], e["updated"] or e["date"]))
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for p, last in urls:
        out.append("  <url>\n    <loc>%s</loc>%s\n  </url>" % (
            xml_escape(base + p), "\n    <lastmod>%s</lastmod>" % last if last else ""))
    out.append("</urlset>")
    return "\n".join(out) + "\n"


def index_json(base, essays):
    rows = []
    for e in sorted(essays, key=lambda e: (e["date"], e["title"]), reverse=True):
        rows.append({
            "slug": e["slug"], "title": e["title"], "subtitle": e["subtitle"], "date": e["date"],
            "updated": e["updated"], "url": "%s/writing/%s/" % (base, e["slug"]), "group": e["group"],
            "excerpt": e["excerpt"], "words": e["words"],
        })
    return rows


# ---------- main ----------

def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    root = Path(__file__).resolve().parent.parent
    ap.add_argument("--content", default=str(root / "content" / "essays"))
    ap.add_argument("--out", default=str(root))
    ap.add_argument("--base-url", default="https://josiahkoplick.com")
    a = ap.parse_args()
    content, out, base = Path(a.content), Path(a.out), a.base_url.rstrip("/")

    files = sorted(content.glob("*.md")) if content.is_dir() else []
    essays, seen = [], {}
    for f in files:
        e = load_essay(f)
        if e["slug"] in seen:
            fail("duplicate slug %r in %s and %s" % (e["slug"], seen[e["slug"]], f.name))
        seen[e["slug"]] = f.name
        essays.append(e)

    cross_link(essays)
    for e in essays:
        set_canon(e)
        set_opening(e)

    creed_src = content.parent / "creed.md"
    has_creed = creed_src.is_file()

    # Essay pages. Previous and next stay inside the piece's own series, in reading order:
    # the Creed by pillar number, the others from older to newer.
    wdir = out / "writing"
    start = next((e for e in essays if e["slug"] == START_SLUG), None)
    pillars = sorted_group(essays, "creed")
    first_pillar = pillars[0] if pillars else None
    for g, _ in GROUPS:
        series = sorted_group(essays, g)
        if g != "creed":
            series.reverse()
        for i, e in enumerate(series):
            write(wdir / e["slug"] / "index.html",
                  essay_page(base, e, series[i - 1] if i > 0 else None, series[i + 1] if i + 1 < len(series) else None,
                             start=start, first_pillar=first_pillar))

    # Remove generated essay folders that no longer have a source.
    if wdir.is_dir():
        for d in wdir.iterdir():
            if d.is_dir() and d.name not in seen:
                shutil.rmtree(d)

    write(wdir / "index.html", archive_page(base, essays, has_creed))
    rows = index_json(base, essays)
    write(wdir / "index.json", json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    by_slug = {e["slug"]: e for e in essays}
    latest = [{"title": r["title"], "subtitle": r["subtitle"], "url": "/writing/%s/" % r["slug"], "date": r["date"],
               "minutes": minutes(by_slug[r["slug"]]), "opening": first_line(by_slug[r["slug"]])}
              for r in [r for r in rows if r["group"] != "creed"][:3]]
    write(wdir / "latest.json", json.dumps({"posts": latest}, ensure_ascii=False, indent=2) + "\n")
    # Full text for the archive's search box. Loaded only when someone starts searching.
    # One line per paragraph, heading or list item, so a search snippet never runs a heading into the text.
    def lines(h):
        h = re.sub(r"<sup[^>]*>.*?</sup>", "", h, flags=re.S)
        h = re.sub(r"</(?:p|h[1-6]|li|blockquote|td|th|dt|dd)>", "\n", h)
        return "\n".join(x for x in (plain(l) for l in h.split("\n")) if x)
    search = [{"slug": e["slug"], "text": lines(e["body_html"])} for e in essays]
    write(wdir / "search.json", json.dumps(search, ensure_ascii=False, separators=(",", ":")) + "\n")

    cdir = out / "creed"
    if has_creed:
        write(cdir / "index.html", creed_page(base, creed_src, essays))
    elif (cdir / "index.html").is_file():
        (cdir / "index.html").unlink()
        try:
            cdir.rmdir()
        except OSError:
            pass

    write_home_creed(out, pillars)
    write(out / "about" / "index.html", about_page(base))
    write(out / "subscribe" / "index.html", subscribe_page(base))
    write(out / "feed.xml", feed_xml(base, essays))
    write(out / "sitemap.xml", sitemap_xml(base, essays, has_creed))
    print("built %d essay(s)%s into %s" % (len(essays), " + creed" if has_creed else "", out))


if __name__ == "__main__":
    main()
