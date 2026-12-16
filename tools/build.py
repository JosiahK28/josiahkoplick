#!/usr/bin/env python3
"""Build the writing section of josiahkoplick.com from markdown essays.

    python3 tools/build.py [--content DIR] [--out DIR] [--base-url URL]

Reads content/essays/*.md (YAML frontmatter + markdown) and writes plain HTML
into the output folder (the repo root by default): writing/, creed/ (only if
content/creed.md exists), about/, subscribe/, feed.xml and sitemap.xml.
Standard library plus `markdown` and `yaml` only. Safe to run again at any time.

Only the whitelisted frontmatter fields below are ever read. Everything else
(note, status, author, tags, project, ...) is ignored and never reaches output.
A file with `draft: true` is skipped whole and leaves no trace in the output.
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
FULL_NAME = "Josiah Noel Koplick"
HOME_TITLE = "Josiah Koplick \u2014 Faith, Power and the Hybrid Right"
HOME_DESC = ("Essays by Josiah Koplick on Christian faith, political realism, personal responsibility and the "
             "reconstruction of the individual.")
# His own public profiles (as already linked from this site). Used for the "Elsewhere" line and schema.org sameAs.
PROFILES = (("X", "https://x.com/EchelonsJK", "@EchelonsJK"),
            ("Instagram", "https://www.instagram.com/s1ah_28/", "@s1ah_28"),
            ("GitHub", "https://github.com/JosiahK28", "JosiahK28"),
            ("Substack", "https://josiahkoplick.substack.com/", "josiahkoplick"))
OG = {}  # slug -> alt text of its social card (og/<slug>.jpg), read from og/manifest.json in main()
TAGLINE = "Essays on faith, power, virtue and the reconstruction of the individual."
WPM = 230
TOC_WORDS = 4000
EMPTY_FEED_STAMP = "2026-01-01T00:00:00Z"
CSS_STYLE_V = "18"
CSS_READ_V = "16"
JS_READ_V = "4"
JS_THEME_V = "1"
JS_SIGNUP_V = "1"
JS_NAV_V = "4"
JS_ARCHIVE_V = "5"
NAV_JS = "/js/nav.js?v=" + JS_NAV_V
JS_SUB_V = "1"
YEAR_JS = "/js/year.js?v=1"
SIGNUP_JS = "/js/signup.js?v=" + JS_SIGNUP_V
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
    e["canon_html"] = "<p>%s</p>" % m.group(3)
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
        # A piece is matched by its title, its subtitle, or both joined either way round. A name that also
        # belongs to an older work not on this site is matched only in full: "The Synthesis of Order" alone
        # means the July 2026 essay, not "The Serpent and the Dove", whose subtitle it now is.
        ns = [x for x in (e["title"], e["subtitle"]) if x and norm_title(x) not in NOT_LINKED_ALONE]
        if e["subtitle"]:
            ns += ["%s: %s" % (e["title"], e["subtitle"]), "%s: %s" % (e["subtitle"], e["title"])]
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
SIGNUP_HEAD = "Letters from the desk."
SIGNUP_DESC = ("New essays on faith, power, virtue and the reconstruction of the individual. "
               "Delivered directly to your inbox.")
SIGNUP_NOTE = ("One email when a new essay goes up, and nothing else. First you get an email from Josiah Koplick asking you to confirm. Click the link in it to finish. "
               "Unsubscribe any time.")

# The piece a new reader should start with; it hands on to the Creed's first pillar.
START_SLUG = "the-serpent-and-the-dove"

# Selected works on the home page, in this order, after the reading guide (which already carries the flagship and
# the Creed). Each may have a chosen excerpt for lists and link previews: his own sentences, word for word, in
# the order he wrote them (the build stops if one is not found in the piece). A piece without one keeps its
# summary or its opening words.
SELECTED = ("the-absurdity-of-life", "where-the-left-begins-and-where-it-ends")
EXCERPTS = {
    "the-absurdity-of-life": (
        "A silence has no one behind it. A curse does. Nobody can lift a silence. A curse can be lifted, and the "
        "claim at the centre of this essay is that the One who spoke it came under it himself to lift it.",),
    "where-the-left-begins-and-where-it-ends": (
        "The distinction has outlived the furniture \u2014 and in two hundred years the left has never once declared "
        "itself satisfied.",
        "That is the fact requiring explanation: left-wing doctrine names no terminus, and names none because its "
        "founding premise forbids one."),
}


def set_excerpt(e):
    """Use the chosen excerpt, after checking every sentence of it against the piece."""
    parts = EXCERPTS.get(e["slug"])
    if not parts:
        return
    text = qtext(e["body_html"] + " " + e["precis_html"])
    for x in parts:
        if qtext(E(x)) not in text:
            fail("EXCERPTS[%r]: not found word for word in the piece:\n  %s" % (e["slug"], x))
    e["excerpt"] = " ".join(parts)


def signup_form(uid, source, note=True):
    return (
        '<form class="signup" action="/api/subscribe" method="post">\n'
        '  <label for="signup-email-%s">Your email address</label>\n'
        '  <input id="signup-email-%s" type="email" name="email" required autocomplete="email" inputmode="email">\n'
        '  <input type="text" name="website" tabindex="-1" autocomplete="off" class="hp" aria-hidden="true">\n'
        '  <input type="hidden" name="source" value="%s">\n'
        '  <button type="submit">Subscribe</button>\n'
        '  <p class="signup-status" role="status" aria-live="polite"></p>\n'
        '%s</form>' % (uid, uid, E(source, quote=True),
                       '  <p class="signup-note">%s</p>\n' % SIGNUP_NOTE if note else "")
    )


def signup_section(uid, source, cls="endmatter"):
    """The signup offered at the end of a page: same heading, words and form everywhere."""
    return ('<section class="%s" aria-labelledby="sign-%s">\n<h2 class="label" id="sign-%s">%s</h2>\n'
            '<p class="intro">%s</p>\n%s\n</section>' % (cls, uid, uid, E(SIGNUP_HEAD), E(SIGNUP_DESC),
                                                         signup_form(uid, source)))


DAYBOOK = "https://josiahk28.github.io/daybook-releases/"

# The menu (and the footer): every destination, in the order a new reader needs them.
MENU_LINKS = (("/", "Home"), ("/philosophy/", "Philosophy"), ("/writing/", "Writing"),
              ("/chimera-creed/", "The Chimera Creed"), ("/about/", "About"), (DAYBOOK, "Daybook"),
              ("/subscribe/", "Subscribe"))
FOOT_LINKS = MENU_LINKS
# The header: two destinations always in sight (Writing, then Philosophy), the rest beside them on wider screens
# (class "sb-x"); everything is also in the menu.
BAR_LINKS = (("/writing/", "Writing", ""), ("/philosophy/", "Philosophy", ""),
             ("/chimera-creed/", "The Chimera Creed", "sb-x"), ("/about/", "About", "sb-x"),
             ("/subscribe/", "Subscribe", "sb-x"))


def _cur(href, current):
    return ' aria-current="page"' if href == current else ""


def elsewhere_links():
    """X, Instagram, GitHub and the feed: secondary, so they live in the menu and the footer."""
    return "".join('<a href="%s">%s</a>' % (E(h, quote=True), E(n)) for n, h, _ in PROFILES if n != "Substack") + \
        '<a href="/feed.xml">RSS</a>'


def site_header(current="", progress=False):
    """The bar at the top of every page: the monogram home, Writing and Philosophy, and the menu.
    Without JavaScript the menu control is a link to the footer, which carries every destination."""
    nav = "".join('<a%s href="%s"%s>%s</a>' % (' class="%s"' % c if c else "", h, _cur(h, current), E(n))
                  for h, n, c in BAR_LINKS)
    bar = ('<span class="sb-progress" aria-hidden="true"><span class="rule-fill"></span></span>\n' if progress else "")
    return ('<header class="sitebar">\n<div class="sb-in">\n'
            '<a class="sb-home" href="/"%s>'
            '<span class="sb-mono" aria-hidden="true">JK</span>'
            '<span class="sb-name">Josiah <span class="sb-sur">Koplick</span></span><span class="sr-only">, home</span></a>\n'
            '<nav class="sb-nav" aria-label="Main">%s</nav>\n'
            '<a class="sb-menu" href="#site-foot" data-menu-fallback><span class="sb-icon" aria-hidden="true"></span>'
            '<span class="sb-menu-l">Menu</span></a>\n'
            '<button class="sb-menu" type="button" aria-expanded="false" aria-controls="site-menu" hidden>'
            '<span class="sb-icon" aria-hidden="true"></span><span class="sb-menu-l">Menu</span></button>\n'
            '</div>\n%s</header>' % (_cur("/", current), nav, bar))


def site_menu(current=""):
    """The panel the menu control opens: seven numbered destinations, then the secondary links."""
    rows = []
    for i, (h, n) in enumerate(MENU_LINKS):
        ext = h.startswith("http")
        rows.append('<li><a href="%s"%s><span class="m-num" aria-hidden="true">%s</span><span class="m-t">%s</span>%s%s</a></li>'
                    % (h, _cur(h, current), ROMAN[i + 1], E(n),
                       '<span class="m-here">This page</span>' if h == current else "",
                       '<span class="m-ext" aria-hidden="true">&#8599;</span><span class="sr-only"> (another site)</span>' if ext else ""))
    return ('<div class="menu" id="site-menu" hidden>\n<nav class="menu-in" aria-label="Menu">\n'
            '<ol class="menu-list">\n%s\n</ol>\n'
            '<p class="menu-else"><span class="m-label">Elsewhere</span> %s</p>\n</nav>\n</div>'
            % ("\n".join(rows), elsewhere_links()))


def site_footer(current=""):
    links = "".join('<a href="%s"%s>%s</a>' % (h, _cur(h, current), E(n)) for h, n in FOOT_LINKS)
    return ('<footer class="foot" id="site-foot">\n'
            '<nav class="foot-nav" aria-label="Footer">%s</nav>\n'
            '<p class="foot-else"><span class="m-label">Elsewhere</span> %s</p>\n'
            '<p class="foot-line">&copy; <span id="year">2026</span> Josiah Noel Koplick'
            ' <span class="foot-mark" aria-hidden="true">&#10022;</span> Iron &middot; Parchment &middot; Gold</p>\n'
            '</footer>' % (links, elsewhere_links()))


def person_ld(base):
    return {"@type": "Person", "@id": base + "/#person", "name": SITE_NAME, "alternateName": FULL_NAME,
            "url": base + "/", "description": TAGLINE,
            "address": {"@type": "PostalAddress", "addressLocality": "Brisbane", "addressCountry": "AU"},
            "sameAs": [h for _, h, _ in PROFILES]}


def website_ld(base):
    return {"@type": "WebSite", "@id": base + "/#website", "name": SITE_NAME, "url": base + "/",
            "description": HOME_DESC, "inLanguage": "en-AU", "publisher": {"@id": base + "/#person"},
            "author": {"@id": base + "/#person"}}


def author_ref(base):
    return {"@id": base + "/#person", "name": SITE_NAME}


def graph_ld(base, url, node=None, crumbs=()):
    """One structured-data graph per page: the site, the man, the page itself and where it sits."""
    graph = [website_ld(base), person_ld(base)]
    if node:
        node = dict(node)
        node.setdefault("@id", url + "#page")
        node.setdefault("url", url)
        node.setdefault("isPartOf", {"@id": base + "/#website"})
        node.setdefault("inLanguage", "en-AU")
        graph.append(node)
    if crumbs:
        items = [("Home", "/")] + list(crumbs)
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "item": base + h} for i, (n, h) in enumerate(items)]})
    return {"@context": "https://schema.org", "@graph": graph}


def card(base, key):
    """The page's social card: its own (og/<key>.jpg, from tools/og.mjs) or the site's."""
    for k in (key, "home"):
        if k and k in OG:
            return base + "/og/%s.jpg" % k, OG[k], "image/jpeg"
    return base + "/og.png", "%s. %s" % (SITE_NAME, TAGLINE), "image/png"


def shell(base, *, title, desc, path, main, og_type="website", noindex=False,
          ld=None, scripts=(), skip_target="main", body_class="read", current="",
          back=("/", SITE_NAME), progress=False, draft_comment="", crumbs=(), og_key=None, dates=None):
    url = base + path
    og_desc = E(desc, quote=True)
    t = E(title, quote=True)
    img, img_alt, img_type = card(base, og_key)
    if ld is not None:
        ld = dict(ld)
        ld.pop("@context", None)
        ld.setdefault("image", img)
    ld_html = '<script type="application/ld+json">\n%s\n</script>\n' % json_ld(graph_ld(base, url, ld, crumbs))
    art = ""
    if og_type == "article" and dates:
        art = ('<meta property="article:published_time" content="%s">\n'
               '<meta property="article:modified_time" content="%s">\n'
               '<meta property="article:author" content="%s/about/">\n' % (dates[0], dates[1] or dates[0], base))
    js = "".join('<script src="%s"></script>\n' % s for s in tuple(scripts) + (NAV_JS, SIGNUP_JS))
    # Reading pages may be set on parchment; the choice is applied before the first paint (no flash).
    theme_js = '<script src="/js/theme.js?v=%s"></script>\n' % JS_THEME_V if "essay-page" in body_class else ""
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
<meta property="og:locale" content="en_AU">
<meta property="og:image" content="{img}">
<meta property="og:image:type" content="{img_type}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{img_alt}">
{art}<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{img}">
<meta name="twitter:image:alt" content="{img_alt}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="alternate" type="application/atom+xml" title="{site}" href="/feed.xml">
<link rel="preload" href="/fonts/fraunces-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/source-serif-4-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/source-serif-4-italic.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/css/style.css?v={sv}">
<link rel="stylesheet" href="/css/read.css?v={rv}">
{theme_js}{ld}</head>
<body class="{bc}">
{draft}<a class="skip" href="#{skip}">Skip to the text</a>

<div class="frame" aria-hidden="true">
  <span class="corner tl"></span><span class="corner tr"></span>
  <span class="corner bl"></span><span class="corner br"></span>
</div>

{header}
{menu}

<div class="stage">
{main}

{footer}
</div>

{js}</body>
</html>
""".format(t=t, desc=og_desc, robots=robots, url=url, og_type=og_type, site=SITE_NAME, base=base,
           sv=CSS_STYLE_V, rv=CSS_READ_V, ld=ld_html, theme_js=theme_js,
           img=E(img, quote=True), img_alt=E(img_alt, quote=True), img_type=img_type, art=art, bc=body_class, draft=draft_comment, skip=skip_target,
           main=main, js=js, header=site_header(current, progress), menu=site_menu(current),
           footer=site_footer(current))


def meta_list(e):
    items = ['<li><time datetime="%s">%s</time></li>' % (e["date"], human_date(e["date"]))]
    items.append("<li>%d min read</li>" % max(1, math.ceil(e["words"] / WPM)))
    if e["updated"]:
        items.append('<li>Updated <time datetime="%s">%s</time></li>' % (e["updated"], human_date(e["updated"])))
    return '<ul class="meta">' + "".join(items) + "</ul>"


# ---------- page builders ----------

# Reading pages: dark by default; this button (shown by js/theme.js) sets the page on parchment and remembers it.
THEME_TOGGLE = ('<p class="theme-line"><button type="button" class="theme-toggle" data-theme-toggle aria-pressed="false" hidden>'
                'Parchment page</button></p>')


def toc_html(h2s):
    """The contents as a disclosure: closed, it is one line with the number of sections; it opens by click, tap,
    Enter or Space, and needs no script."""
    lis = "".join('<li><a href="#%s">%s</a></li>' % (E(i, quote=True), E(n)) for i, n in h2s)
    # When most headings carry their own number ("IV. The Spectrum", "2. Method"), add no second numeral.
    own = sum(1 for _, n in h2s if re.match(r"(?:[IVXLC]+|\d+)[.):]\s", n))
    numbered = own * 3 >= len(h2s) * 2
    return ('<nav class="toc%s" aria-label="Contents">\n<details>\n<summary><span class="label">Contents</span> '
            '<span class="toc-n">%d sections</span></summary>\n<ol>%s</ol>\n</details>\n</nav>'
            % (" numbered" if numbered else "", len(h2s), lis))


PHIL_MIN = [0]  # the introduction's reading time, once built; 0 while there is no /philosophy/ page


def further_reading(e, start, first_pillar):
    """Where a reader goes next from this piece: the shortest way into the whole, and the pieces it belongs with."""
    items = []
    if e["group"] == "creed":
        items.append({"kind": "The whole Creed", "title": "The Chimera Creed", "href": "/chimera-creed/",
                      "length": "7 pillars", "sub": "All seven pillars, each with its article."})
    if e["slug"] == START_SLUG and first_pillar:
        items.append({"kind": "The principles", "title": "Pillar I: %s" % pillar_name(first_pillar["title"]),
                      "href": "/writing/%s/" % first_pillar["slug"], "length": "%d min" % minutes(first_pillar),
                      "sub": "The seven pillars of the Chimera Creed, one at a time."})
        items.append({"kind": "The whole Creed", "title": "The Chimera Creed", "href": "/chimera-creed/",
                      "length": "7 pillars", "sub": "All seven pillars, each with its article."})
    if start and e is not start and e["group"] in ("creed", "essay", "paper"):
        items.append({"kind": "The full argument", "title": start["title"], "href": "/writing/%s/" % start["slug"],
                      "length": "%d min" % minutes(start), "sub": "Part One: the philosophy. Part Two: the politics."})
    if e["group"] in ("creed", "essay", "paper"):
        if PHIL_MIN[0]:
            items.append({"kind": "The introduction", "title": "The Hybrid Right", "href": "/philosophy/",
                          "length": "%d min" % PHIL_MIN[0], "sub": "An introduction to the philosophy behind the work."})
    if not items:
        return ""
    return ('<nav class="further" aria-labelledby="further-h">\n<h2 class="label" id="further-h">Further reading</h2>\n'
            '%s\n</nav>' % guide_list(items))


def end_of_article(e, prev_e, next_e, url, start, first_pillar):
    """The same close under every piece: further reading, previous and next, the signup, copy and share,
    back to the top, back to the archive."""
    out = [further_reading(e, start, first_pillar)]
    p = []
    if prev_e:
        p.append('<a class="prev" href="/writing/%s/" rel="prev"><span class="dir">&larr; Previous</span><span class="t">%s</span></a>'
                 % (prev_e["slug"], E(prev_e["title"])))
    if next_e:
        p.append('<a class="next" href="/writing/%s/" rel="next"><span class="dir">Next &rarr;</span><span class="t">%s</span></a>'
                 % (next_e["slug"], E(next_e["title"])))
    elif e["group"] == "creed" and start:
        # After the last pillar the series hands on to the essay that makes the whole case.
        p.append('<a class="next onward" href="/writing/%s/"><span class="dir">The Creed is complete. Onward &rarr;</span>'
                 '<span class="t">%s</span></a>' % (start["slug"], E(start["title"])))
    if e["group"] == "creed":
        p.append('<a class="pager-all" href="/chimera-creed/">All seven pillars</a>')
    if p:
        out.append('<nav class="pager" aria-label="%s">\n%s\n</nav>' % (PAGER_LABEL[e["group"]], "\n".join(p)))
    out.append(signup_section("essay", "/writing/%s/" % e["slug"]))
    share = "https://x.com/intent/post?url=%s&text=%s" % (
        urllib.parse.quote(url, safe=""), urllib.parse.quote(e["title"], safe=""))
    out.append(
        '<div class="actions">\n'
        '<button type="button" class="btn" data-copy data-url="%s" hidden>Copy the link</button>\n'
        '<input class="copy-field" type="text" readonly aria-label="Link to this page" hidden>\n'
        '<span class="copy-status" role="status" aria-live="polite"></span>\n'
        '<a class="share" href="%s" rel="noopener noreferrer" target="_blank">Share on X</a>\n'
        '</div>' % (E(url, quote=True), E(share, quote=True)))
    out.append('<nav class="endnav" aria-label="Leave this page">\n'
               '<a href="#top">Back to top &uarr;</a>\n<a href="/writing/">&larr; Return to the archive</a>\n</nav>')
    return "\n".join(x for x in out if x)


def essay_page(base, e, prev_e, next_e, start=None, first_pillar=None):
    path = "/writing/%s/" % e["slug"]
    url = base + path
    pieces = ['<main class="read-wrap" id="main">\n<article>\n<header>']
    place = ""
    if e["group"] == "creed" and e["order"]:
        place = ' <span class="kicker-n">&middot; %s of VII</span>' % ROMAN[e["order"]]
    kicker_href = "/chimera-creed/" if e["group"] == "creed" else "/writing/#%s" % GROUP_ID[e["group"]]
    pieces.append('<p class="kicker"><a href="%s">%s</a>%s</p>' % (kicker_href, E(GROUP_KICKER[e["group"]]), place))
    pieces.append("<h1>%s</h1>" % E(e["title"]))
    if e["subtitle"]:
        pieces.append('<p class="subtitle">%s</p>' % E(e["subtitle"]))
    pieces.append(meta_list(e))
    pieces.append(THEME_TOGGLE)
    pieces.append(page_art(e["slug"]))
    # Each pillar points back to the essay that makes the whole case.
    if e["group"] == "creed" and start:
        pieces.append('<p class="series-note">Part of the Chimera Creed. The full case is in '
                      '<a href="/writing/%s/"><em>%s</em></a>.</p>' % (start["slug"], E(start["title"])))
    pieces.append('<hr class="head-rule">\n</header>')

    if e["precis_html"]:
        noun = "paper" if e["group"] == "paper" else "essay"
        pieces.append(
            '<aside class="precis" aria-labelledby="precis-h">\n<h2 class="label" id="precis-h">Pr&eacute;cis</h2>\n'
            '<div class="precis-body">%s</div>\n<a class="precis-jump" href="#essay-body">Read the full %s &darr;</a>\n</aside>'
            % (e["precis_html"], noun))

    if e["words"] > TOC_WORDS and len(e["h2s"]) >= 2:
        pieces.append(toc_html(e["h2s"]))

    pieces.append('<div class="prose" id="essay-body">\n%s\n</div>' % e["body_html"])
    pieces.append(AUTHOR_NOTE + "\n</article>")

    pieces.append(end_of_article(e, prev_e, next_e, url, start, first_pillar))
    pieces.append("</main>")

    ld = {
        "@type": "Article" if e["group"] == "paper" else "BlogPosting",
        "headline": e["title"], "description": e["excerpt"],
        "datePublished": e["date"], "dateModified": e["updated"] or e["date"],
        "mainEntityOfPage": url, "wordCount": e["words"], "timeRequired": "PT%dM" % minutes(e),
        "author": author_ref(base), "publisher": {"@id": base + "/#person"},
    }
    if e["subtitle"]:
        ld["alternativeHeadline"] = e["subtitle"]
    if e["group"] == "creed":
        ld["isPartOf"] = [{"@id": base + "/#website"}, {"@id": base + "/chimera-creed/#page"}]
        ld["position"] = e["order"]
        crumbs = (("The Chimera Creed", "/chimera-creed/"), (pillar_name(e["title"]), path))
    else:
        crumbs = (("Writing", "/writing/"), (e["title"], path))
    return shell(base, title="%s — %s" % (e["title"], SITE_NAME), desc=e["excerpt"] or TAGLINE,
                 path=path, main="\n".join(pieces), og_type="article", ld=ld, scripts=(YEAR_JS, "/js/read.js?v=" + JS_READ_V),
                 back=("/writing/", "All writing"), progress=True, body_class="read essay-page",
                 crumbs=crumbs, og_key=e["slug"], dates=(e["date"], e["updated"]))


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


def archive_page(base, essays, has_creed, begin=""):
    if not essays:
        main = (
            '<main class="read-wrap empty" id="main">\n<header>\n<p class="kicker">Writing</p>\n'
            '<h1 class="hero"><span class="line one">Nothing forged</span> <span class="line two"><span class="molten">here yet.</span></span></h1>\n'
            '<p class="lede">The first essay is still being written. Leave your email and you will get a note when it goes up.</p>\n'
            '</header>\n' + signup_section("archive", "/writing/", "signup-box") + '\n</main>')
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

        if begin:
            parts.append(begin)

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
        if any(e["group"] == "creed" for e in essays):
            parts.append('<p class="more"><a href="/chimera-creed/">The seven pillars with their articles &rarr;</a></p>')
        elif has_creed:
            parts.append('<p class="more"><a href="/creed/">Read the Chimera Creed in full &rarr;</a></p>')
        parts.append('<p class="no-match" hidden><span data-none></span> <button type="button" data-clear>Show everything.</button></p>')
        parts.append(signup_section("archive", "/writing/", "signup-box") + '\n</main>')
        main = "\n".join(parts)
    ld = {"@type": "CollectionPage", "name": "Writing", "description": "Essays, papers and poems by Josiah Koplick.",
          "author": author_ref(base),
          "hasPart": [{"@id": "%s/writing/%s/#page" % (base, e["slug"]), "headline": e["title"],
                       "url": "%s/writing/%s/" % (base, e["slug"])}
                      for e in sorted(essays, key=lambda e: (e["date"], e["title"]), reverse=True)]}
    return shell(base, title="Writing: Essays, Papers and Poems — %s" % SITE_NAME,
                 desc="Essays, papers and poems by Josiah Koplick on faith, power, virtue and the reconstruction of "
                      "the individual: the Hybrid Right, the Chimera Creed and the work around them.",
                 path="/writing/", main=main, ld=ld,
                 scripts=(YEAR_JS, "/js/archive.js?v=" + JS_ARCHIVE_V), current="/writing/",
                 crumbs=(("Writing", "/writing/"),))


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
    ("Philosophy", "/philosophy/", "Start here"),
    ("The Chimera Creed", "/chimera-creed/", "Seven pillars"),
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
    # Why I Write: Josiah's approved text (2026-12-16).
    "I write because I believe many people are lost in the illusions of this age, and I want them to see the truth.",
    "I know those illusions from the inside. The systems I trusted were built on illusions, and when they failed, most "
    "of what I had built failed with them. What was left was reality: harder than what I had believed, but solid "
    "enough to build on.",
    "Illusion is the most expensive thing a man can own. Love that depends on an illusion ends the day the illusion "
    "breaks. A life built on one does the same. Many people are paying that price now without knowing what they are "
    "paying for.",
    "So I write to name what is false and to set out what is true, as plainly as I can. The essays test the argument, "
    "and the papers bring the evidence. All of it is written so a reader can see clearly, and then act on what he sees.",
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

# The About page in four parts. The paragraphs are his approved text, unchanged and in full; the headings and the
# "see" lines after them are the page's own way into the work.
ABOUT_PARTS = (
    ("I. The Reconstruction", (0, 1), (("/philosophy/", "The Hybrid Right: an introduction"),)),
    ("II. What I Believe", (3,), (("/chimera-creed/", "The Chimera Creed: the seven pillars"),
                                  ("/writing/the-serpent-and-the-dove/", "The Serpent and the Dove: the full argument"))),
    ("III. Why I Write", (4, 5, 6, 7), (("/writing/", "The archive: essays, papers and poems"),)),
    ("IV. What I Build", (8,), (("https://josiahk28.github.io/daybook-releases/", "Daybook"),)),
)


def about_page(base):
    lis = "\n".join('<li><a href="%s">%s<span class="where">%s</span></a></li>' % (E(h, quote=True), E(n), E(w))
                    for n, h, w in ABOUT_LINKS)
    used = {i for _, idx, _ in ABOUT_PARTS for i in idx} | {2, len(ABOUT_PARAS) - 1}
    if used != set(range(len(ABOUT_PARAS))):
        fail("ABOUT_PARTS leaves out an About paragraph")
    parts = []
    for head, idx, see in ABOUT_PARTS:
        sid = slugify(head)
        links = " ".join('<a href="%s">%s <i aria-hidden="true">&rarr;</i></a>' % (E(h, quote=True), E(t)) for h, t in see)
        parts.append('<section class="about-part" aria-labelledby="%s">\n<h2 id="%s">%s</h2>\n%s\n<p class="see">%s</p>\n</section>'
                     % (sid, sid, E(head), "\n".join("<p>%s</p>" % E(ABOUT_PARAS[i]) for i in idx), links))
    main = (
        '<main class="read-wrap about" id="main">\n<header>\n<p class="kicker">About</p>\n'
        '<h1 class="hero"><span class="line one">Josiah</span> <span class="line two"><span class="molten">Koplick</span></span></h1>\n'
        '<p class="lede">%s</p>\n</header>\n<div class="head-rule" role="presentation"></div>\n'
        '<div class="prose">\n<p class="motto">%s</p>\n<p class="about-open">%s</p>\n%s\n'
        '<section class="about-part" aria-labelledby="v-where-to-find-me">\n<h2 id="v-where-to-find-me">V. Where to Find Me</h2>\n'
        '<p>%s</p>\n</section>\n</div>\n'
        '<ol class="links" aria-label="Where to find me">\n%s\n</ol>\n%s\n</main>'
        % (E(TAGLINE), E(ABOUT_MOTTO), E(ABOUT_PARAS[2]), "\n".join(parts), E(ABOUT_PARAS[-1]), lis,
           signup_section("about", "/about/")))
    ld = {"@type": "ProfilePage", "name": "About Josiah Koplick", "mainEntity": {"@id": base + "/#person"}}
    return shell(base, title="About — %s" % SITE_NAME,
                 desc="About Josiah Koplick (Josiah Noel Koplick): what he lost in 2026, the Hybrid Right that came "
                      "out of it, the Chimera Creed, and why he writes.",
                 path="/about/", main=main, ld=ld, scripts=(YEAR_JS,), current="/about/", crumbs=(("About", "/about/"),))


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
        '<h1>%s</h1>\n'
        '<p class="subtitle">%s</p>\n'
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
        '</main>') % (E(SIGNUP_HEAD), E(SIGNUP_DESC))
    return shell(base, title="Subscribe — %s" % SITE_NAME,
                 desc="Letters from the desk: an email from Josiah Koplick when a new essay goes up. Nothing else. "
                      "Unsubscribe any time.",
                 path="/subscribe/", main=main, scripts=(YEAR_JS, "/js/subscribe.js?v=" + JS_SUB_V),
                 current="/subscribe/", ld={"@type": "WebPage", "name": "Subscribe"},
                 crumbs=(("Subscribe", "/subscribe/"),))


# ---------- quoting the published work ----------

def qtext(fragment):
    """Plain text for comparing quotations: inline tags vanish without leaving a space (so a linked pillar name
    reads the same as a bold one), block tags become spaces, quotes and spaces are evened out."""
    fragment = re.sub(r"<sup[^>]*>.*?</sup>", "", fragment, flags=re.S)
    fragment = re.sub(r"</?(?:a|em|strong|i|b|cite|span|code)\b[^>]*>", "", fragment)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    t = html.unescape(fragment)
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", t).strip()


def quote_corpus(essays):
    """Everything published on the site in his own words: the pieces and the About text."""
    return " \n ".join([qtext(e["body_html"]) for e in essays] + [qtext(E(p)) for p in ABOUT_PARAS])


# ---------- reading guides ----------

def guide_li(num, item):
    """One line of a reading guide, set like the Creed on the Writing page: a numeral hanging in the margin,
    a small italic label, the title with a dotted leader to its length, then one line under it."""
    kind = '<span class="r-kind">%s</span>' % E(item["kind"]) if item.get("kind") else ""
    sub = '<span class="r-sub">%s</span>' % E(item["sub"]) if item.get("sub") else ""
    return ('<li><a class="row pillar-row guide-row" href="%s"><span class="r-num" aria-hidden="true">%s</span>'
            '<span class="r-main">%s<span class="r-line"><span class="r-title">%s</span>'
            '<span class="r-dots" aria-hidden="true"></span><span class="r-len">%s</span></span>%s</span></a></li>'
            % (E(item["href"], quote=True), num, kind, E(item["title"]), E(item["length"]), sub))


def guide_list(items):
    return '<ol class="contents guide">\n%s\n</ol>' % "\n".join(guide_li(ROMAN[i + 1], x) for i, x in enumerate(items))


def paths(phil_minutes, pillars, start):
    """Where to begin: the introduction (the shortest way in), the principles, the full argument."""
    out = []
    if phil_minutes:
        out.append({"kind": "The introduction", "title": "The Hybrid Right", "href": "/philosophy/",
                    "length": "%d min" % phil_minutes, "sub": "An introduction to the philosophy behind the work."})
    if pillars:
        lo, hi = min(minutes(e) for e in pillars), max(minutes(e) for e in pillars)
        out.append({"kind": "The principles", "title": "The Chimera Creed", "href": "/chimera-creed/",
                    "length": ("%d to %d min each" % (lo, hi)) if lo != hi else "%d min each" % lo,
                    "sub": "Seven principles governing the reconstruction of the individual."})
    if start:
        out.append({"kind": "The full argument", "title": start["title"],
                    "href": "/writing/%s/" % start["slug"], "length": "%d min" % minutes(start),
                    "sub": "Part One: the philosophy. Part Two: the politics.", "minutes": minutes(start)})
    return out


def where_to_begin(items, uid):
    if not items:
        return ""
    return ('<section class="begin" aria-labelledby="begin-%s" data-begin>\n'
            '<h2 class="part" id="begin-%s">Where to begin</h2>\n%s\n</section>' % (uid, uid, guide_list(items)))


# ---------- the introduction: /philosophy/ ----------

def philosophy_page(base, src, essays, corpus):
    """The Hybrid Right, introduced in his own words. Every paragraph and list item in content/philosophy.md must be
    found word for word in the published pieces or the About text: the build stops if one is not, so nothing on
    this page can be put in his mouth. Headings, "Source:" lines and the figure are the page's own."""
    meta, body = split_frontmatter(src.read_text(encoding="utf-8"), src)
    title = str(meta.get("title") or "The Hybrid Right").strip()
    subtitle = str(meta.get("subtitle") or "").strip()
    summary = str(meta.get("summary") or subtitle or title).strip()
    body = re.sub(r"<!--(?!\s*further-reading).*?-->\s*", "", body, flags=re.S)

    md = new_md()
    h = md.convert(body)
    h = re.sub(r"<p>Source:\s*(.*?)</p>", r'<p class="source">From \1</p>', h, flags=re.S)

    checked = re.sub(r"<figure\b.*?</figure>", "", h, flags=re.S)
    for m in re.finditer(r"<(p|li)>(.*?)</\1>", checked, re.S):
        t = qtext(m.group(2))
        if t and t not in corpus:
            fail("%s: not found word for word in the published writing:\n  %s" % (src, t[:200]))

    words = len(qtext(re.sub(r'<p class="source">.*?</p>|<figure\b.*?</figure>', "", h, flags=re.S)).split())
    mins = max(1, math.ceil(words / WPM))

    # Further reading: the full argument, the Creed, then the other essays and papers, newest first.
    by_slug = {e["slug"]: e for e in essays}
    start = by_slug.get(START_SLUG)
    reading = []
    if start:
        reading.append({"title": start["title"], "href": "/writing/%s/" % start["slug"],
                        "length": "%d min" % minutes(start), "sub": "The full argument: the philosophy, then the politics."})
    pillars = sorted_group(essays, "creed")
    if pillars:
        reading.append({"title": "The Chimera Creed", "href": "/chimera-creed/", "length": "7 pillars",
                        "sub": "The seven pillars, each with its article."})
    for e in sorted((e for e in essays if e["group"] in ("essay", "paper") and e is not start),
                    key=lambda e: (e["date"], e["title"]), reverse=True):
        reading.append({"title": e["title"], "href": "/writing/%s/" % e["slug"], "length": "%d min" % minutes(e),
                        "sub": e["subtitle"]})
    h = h.replace("<!-- further-reading -->", guide_list(reading))

    toc = [(t["id"], t["name"]) for t in md.toc_tokens if t["level"] == 2]
    closing = ""
    if pillars or start:
        links = []
        if pillars:
            links.append('<a href="/chimera-creed/">Read the seven pillars <i aria-hidden="true">&rarr;</i></a>')
        if start:
            links.append('<a href="/writing/%s/">Read the full argument <i aria-hidden="true">&rarr;</i></a>' % start["slug"])
        closing = '<nav class="closing-links" aria-label="Keep reading">\n%s\n</nav>' % "\n".join(links)

    line_two = title.split()[-1]
    line_one = title[: -len(line_two)].strip()
    main = (
        '<main class="read-wrap philosophy" id="main">\n<article>\n<header>\n<p class="kicker">Philosophy</p>\n'
        '<h1 class="hero"><span class="line one">%s</span> <span class="line two"><span class="molten">%s</span></span></h1>\n'
        '%s<ul class="meta"><li>%d min read</li><li>Quoted from the published essays</li></ul>\n%s\n'
        '<hr class="head-rule">\n</header>\n%s\n'
        '<div class="prose" id="essay-body">\n%s\n</div>\n%s\n</article>\n'
        '%s\n</main>'
        % (E(line_one), E(line_two), '<p class="subtitle">%s</p>\n' % E(subtitle) if subtitle else "", mins,
           THEME_TOGGLE, toc_html(toc), h, closing, signup_section("philosophy", "/philosophy/")))
    url = base + "/philosophy/"
    ld = {"@type": "Article", "headline": title, "alternativeHeadline": subtitle, "description": summary,
          "mainEntityOfPage": url, "author": author_ref(base), "publisher": {"@id": base + "/#person"},
          "about": [{"@type": "Thing", "name": "The Hybrid Right"}, {"@type": "Thing", "name": "The Chimera Creed"}]}
    page = shell(base, title="%s: An Introduction — %s" % (title, SITE_NAME), desc=summary, path="/philosophy/", main=main,
                 og_type="article", ld=ld, scripts=(YEAR_JS,), current="/philosophy/", progress=True,
                 body_class="read essay-page", crumbs=(("Philosophy", "/philosophy/"),), og_key="philosophy")
    return page, mins


# ---------- the Creed overview: /chimera-creed/ ----------

# Under the Creed's opening, how it belongs to the Hybrid Right: his words from The Absurdity of Life, checked.
CREED_RELATION = ("In Greek myth the Chimera was a lion, a goat and a serpent, each whole in one body. A blend would "
                  "leave a man half believer and half realist, lukewarm in both. The Chimera keeps the dove\u2019s heart "
                  "whole and the serpent\u2019s eye whole, in one body, under one Head.",
                  "the-absurdity-of-life", "the-chimera", "The Chimera")


def creed_overview(base, pillars, start, corpus="", have=()):
    """The seven pillars on one page: each one's canonical article, word for word, and the way to its essay."""
    lo, hi = min(minutes(e) for e in pillars), max(minutes(e) for e in pillars)
    each = ("%d to %d min each" % (lo, hi)) if lo != hi else "%d min each" % lo
    items = []
    for i, e in enumerate(pillars):
        n = ROMAN[e["order"] if e["order"] and e["order"] < len(ROMAN) else i + 1]
        text = e.get("canon_html") or "<p>%s</p>" % E(e["excerpt"])
        items.append(
            '<li class="article" id="pillar-%s">\n<h2><a href="/writing/%s/"><span class="a-n">%s</span>'
            '<span class="sr-only">. </span>%s</a></h2>\n<blockquote class="a-text">\n%s\n</blockquote>\n'
            '<p class="a-more"><a href="/writing/%s/">Read Pillar %s <i aria-hidden="true">&rarr;</i></a>'
            ' <span class="a-len">%d min</span></p>\n</li>'
            % (n.lower(), e["slug"], n, E(pillar_name(e["title"])), text, e["slug"], n, minutes(e)))
    text, slug, anchor, section = CREED_RELATION
    relation = ""
    if slug not in have:
        pass  # the piece it quotes is not on the site: leave the passage out
    elif corpus and qtext(E(text)) in corpus:
        relation = ('<p>%s</p>\n<p class="source">From <a href="/writing/%s/#%s"><em>The Absurdity of Life</em>, %s</a></p>\n'
                    % (E(text), slug, anchor, E(section)))
    elif corpus:
        fail("CREED_RELATION: not found word for word in the published writing")
    case = ""
    if start:
        case = ('<p class="series-note">The full case for the Creed is in <a href="/writing/%s/"><em>%s</em></a>. '
                'For a shorter way in, read <a href="/philosophy/">the introduction</a>.</p>\n'
                % (start["slug"], E(start["title"])))
    main = (
        '<main class="read-wrap creed-overview" id="main">\n<header>\n<p class="kicker">The Chimera Creed</p>\n'
        '<h1 class="hero"><span class="line one">The Chimera</span> <span class="line two"><span class="molten">Creed</span></span></h1>\n'
        '<p class="subtitle">Seven principles of reconstruction.</p>\n'
        '<ul class="meta"><li>Seven pillars</li><li>%s</li></ul>\n%s<hr class="head-rule">\n</header>\n'
        '<div class="prose creed-intro">\n<p>%s</p>\n<p class="source">From <a href="/about/">About</a></p>\n%s</div>\n'
        '<ol class="articles">\n%s\n</ol>\n'
        '%s\n</main>'
        % (each, case, E(ABOUT_PARAS[3]), relation, "\n".join(items), signup_section("creed", "/chimera-creed/")))
    url = base + "/chimera-creed/"
    desc = "The Chimera Creed by Josiah Koplick: seven pillars, from the Sovereignty of Christ to the Vocation of Renewal."
    ld = {"@type": "CollectionPage", "name": "The Chimera Creed", "description": desc, "author": author_ref(base),
          "hasPart": [{"@id": "%s/writing/%s/#page" % (base, e["slug"]), "headline": e["title"],
                       "url": "%s/writing/%s/" % (base, e["slug"])} for e in pillars]}
    return shell(base, title="The Chimera Creed: Seven Pillars — %s" % SITE_NAME, desc=desc, path="/chimera-creed/",
                 main=main, ld=ld, scripts=(YEAR_JS,), current="/chimera-creed/",
                 crumbs=(("The Chimera Creed", "/chimera-creed/"),), og_key="chimera-creed")


# ---------- the home page's built blocks ----------
# index.html is written by hand, except what sits between <!-- build:NAME --> and <!-- /build:NAME -->.

# Artwork for the reading directory and the selected works: engraved gold on black, made for this site and
# served exactly as supplied (art/, no recompression). Each picture belongs to one work and is used only for it.
# The pictures sit beside or above their linked title, so they carry no alt text of their own (alt="").
ART_IMG = {
    # The reading paths, by kind: square, 384 x 384.
    "The introduction": ("/art/hybrid-right-384.webp", 384, 384),     # an antique compass
    "The principles": ("/art/chimera-creed-384.webp", 384, 384),       # seven pillars under one pediment
    "The full argument": ("/art/serpent-and-dove-384.webp", 384, 384), # the dove above the serpent (Matthew 10:16)
    # The selected works, by slug: panoramic covers, 1200 x 400.
    "the-absurdity-of-life": ("/art/absurdity-of-life-1200.webp", 1200, 400),  # the boulder, the slope, the cross
    "where-the-left-begins-and-where-it-ends": ("/art/where-the-left-begins-1200.webp", 1200, 400),  # the assembly
}
# The same engravings at the head of their own pages, under the title and the meta line. Here the picture stands alone
# (no link beside it), so it says what it shows. "plate": a 3:1 panorama across the reading column; "emblem": the square,
# small and centred.
PAGE_ART = {
    "the-absurdity-of-life": ("the-absurdity-of-life", "plate",
                              "Engraving: a man in a tunic pushes a great boulder up a mountain slope, towards a small "
                              "cross on the far summit."),
    "where-the-left-begins-and-where-it-ends": ("where-the-left-begins-and-where-it-ends", "plate",
                                                "Engraving: a speaker at a lectern addresses a crowded semicircular "
                                                "assembly; behind the benches a doorway stands open onto light."),
    "the-serpent-and-the-dove": ("The full argument", "emblem",
                                 "Engraving: a dove with outspread wings above a coiled serpent."),
}


def page_art(slug):
    """The engraving for a piece's own page, or nothing. Above the fold, so it loads at once; its size is declared,
    so the text under it never moves."""
    if slug not in PAGE_ART:
        return ""
    key, kind, alt = PAGE_ART[slug]
    src, w, h = ART_IMG[key]
    sizes = ' sizes="(min-width: 44rem) 38rem, 100vw"' if kind == "plate" else ""
    return ('<figure class="page-art page-art-%s"><img src="%s" width="%d" height="%d" alt="%s" decoding="async"'
            ' fetchpriority="high"%s></figure>' % (kind, src, w, h, E(alt, quote=True), sizes))


# The quieter destinations under the three paths (the header, the hero and Selected works carry Writing).
HOME_ALSO = (("/about/", "About", "The man behind the work."),
             (DAYBOOK, "Daybook", "An Android app for sleep, spending and habits."))


def art_img(key, lazy=False, sizes=""):
    """Lazy pictures wait for the scroll. Eager ones (the directory, just under the hero) are fetched at low
    priority, so they do not hold up the stylesheets and fonts that paint the hero's question first."""
    src, w, h = ART_IMG[key]
    return ('<img src="%s" width="%d" height="%d" alt=""%s decoding="async"%s>'
            % (src, w, h, ' loading="lazy"' if lazy else ' fetchpriority="low"', ' sizes="%s"' % sizes if sizes else ""))


def home_begin(items):
    """Where to begin: the reading directory straight after the hero. Three illustrated paths (the introduction,
    the principles, the full argument), then the two quieter destinations, About and Daybook."""
    if not items:
        return ""
    rows = []
    for i, x in enumerate(items):
        art = ('<span class="h-art">%s</span>' % art_img(x["kind"])) if x["kind"] in ART_IMG else ""
        rows.append(
            '<li><a class="h-path" href="%s">%s<span class="h-path-text">'
            '<span class="h-top"><span class="h-kind"><span class="h-num" aria-hidden="true">%s</span> %s</span>'
            '<span class="h-meta">%s <span class="h-go" aria-hidden="true">&rarr;</span></span></span>'
            '<span class="h-title">%s</span><span class="h-sub">%s</span></span></a></li>'
            % (E(x["href"], quote=True), art, ROMAN[i + 1], E(x["kind"]), E(x["length"]), E(x["title"]), E(x["sub"])))
    also = []
    for h, n, note in HOME_ALSO:
        ext = h.startswith("http")
        also.append('<li><a href="%s"><span class="ha-t">%s%s</span><span class="ha-n">%s</span>'
                    '<span class="ha-go" aria-hidden="true">%s</span></a></li>'
                    % (E(h, quote=True), E(n), '<span class="sr-only"> (another site)</span>' if ext else "",
                       E(note), "&#8599;" if ext else "&rarr;"))
    return ('<section class="h-dir" id="begin" aria-labelledby="begin-h" tabindex="-1">\n'
            '<h2 class="h-h2" id="begin-h">Where to begin</h2>\n'
            '<ol class="h-paths">\n%s\n</ol>\n'
            '<ul class="h-also" aria-label="Also here">\n%s\n</ul>\n</section>' % ("\n".join(rows), "\n".join(also)))


def home_creed(pillars):
    """The seven pillars, each a row that opens its article, with the way to the overview."""
    if not pillars:
        return ""
    rows = []
    for i, e in enumerate(pillars):
        n = ROMAN[e["order"] if e["order"] and e["order"] < len(ROMAN) else i + 1]
        rows.append('<li><a href="/writing/%s/"><span class="p-num" aria-hidden="true">%s</span>'
                    '<span class="p-main"><span class="p-t"><span class="sr-only">Pillar %s: </span>%s</span>'
                    '<span class="p-len">%d min <span class="p-go" aria-hidden="true">&rarr;</span></span></span></a></li>'
                    % (e["slug"], n, n, E(pillar_name(e["title"])), minutes(e)))
    return ('<section class="h-sec h-creed" aria-labelledby="creed-h">\n<div class="h-creed-head">\n'
            '<h2 class="h-h2" id="creed-h">The Chimera Creed</h2>\n'
            '<p class="h-intro">Seven principles of reconstruction.</p>\n'
            '<a class="cta cta-line h-all" href="/chimera-creed/">Explore all seven pillars <span aria-hidden="true">&rarr;</span></a>\n'
            '</div>\n<ol class="h-pillars">\n%s\n</ol>\n</section>' % "\n".join(rows))


def home_selected(essays):
    """Selected works: each piece as its own release, with a drawing (or a lettered cover), what it is, its
    title, subtitle, excerpt and length. The archive link follows."""
    by_slug = {e["slug"]: e for e in essays}
    rows = []
    for slug in SELECTED:
        e = by_slug.get(slug)
        if not e:
            continue
        art = (art_img(slug, lazy=True, sizes="(min-width: 52rem) 34rem, 100vw") if slug in ART_IMG
               else '<span class="cover-letter" aria-hidden="true">%s</span>' % E(e["title"][:1]))
        sub = '<span class="h-subtitle">%s</span>' % E(e["subtitle"]) if e["subtitle"] else ""
        noun = {"paper": "paper", "poem": "poem"}.get(e["group"], "essay")
        rows.append(
            '<li><a class="h-cover" href="/writing/%s/"><span class="cover-art">%s</span><span class="cover-text">'
            '<span class="h-kind">%s <span aria-hidden="true">&middot;</span> <time datetime="%s">%s</time></span>'
            '<span class="h-title">%s</span>%s<span class="h-excerpt">%s</span>'
            '<span class="h-meta">%d min <span aria-hidden="true">&middot;</span> Read the %s '
            '<span class="h-go" aria-hidden="true">&rarr;</span></span></span></a></li>'
            % (e["slug"], art, GROUP_KICKER[e["group"]], e["date"], human_date(e["date"]), E(e["title"]), sub,
               E(e["excerpt"]), minutes(e), noun))
    if not rows:
        return ""
    return ('<section class="h-sec h-works" aria-labelledby="selected-h">\n'
            '<h2 class="h-h2" id="selected-h">Selected works</h2>\n<ol class="h-covers">\n%s\n</ol>\n'
            '<p class="h-after"><a class="text-link" href="/writing/">Everything in the archive '
            '<span aria-hidden="true">&rarr;</span></a> <span class="h-after-n">Essays, papers and poetry.</span></p>\n'
            '</section>' % "\n".join(rows))


def home_blocks(items, essays=(), pillars=()):
    by_kind = {x["kind"]: x for x in items}
    intro = by_kind.get("The introduction")
    hero = ['<a class="cta cta-gold" href="%s">Explore the philosophy%s</a>'
            % (intro["href"] if intro else "/philosophy/",
               ' <span class="cta-sub">%s<span class="cta-x"> read</span></span>' % intro["length"] if intro else ""),
            '<a class="cta cta-line" href="/writing/">Browse writing</a>']
    return {"hero-begin": '<div class="actions">\n%s\n</div>' % "\n".join(hero),
            "where-to-begin": home_begin(items),
            "creed": home_creed(pillars),
            "selected": home_selected(essays)}


def home_head(base):
    img, alt, typ = card(base, "home")
    t, d = E(HOME_TITLE, quote=True), E(HOME_DESC, quote=True)
    return "\n".join([
        "<title>%s</title>" % t,
        '<meta name="description" content="%s">' % d,
        '<link rel="canonical" href="%s/">' % base,
        '<meta property="og:type" content="website">',
        '<meta property="og:title" content="%s">' % t,
        '<meta property="og:description" content="%s">' % d,
        '<meta property="og:url" content="%s/">' % base,
        '<meta property="og:site_name" content="%s">' % SITE_NAME,
        '<meta property="og:locale" content="en_AU">',
        '<meta property="og:image" content="%s">' % E(img, quote=True),
        '<meta property="og:image:type" content="%s">' % typ,
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        '<meta property="og:image:alt" content="%s">' % E(alt, quote=True),
        '<meta name="twitter:card" content="summary_large_image">',
        '<meta name="twitter:title" content="%s">' % t,
        '<meta name="twitter:description" content="%s">' % d,
        '<meta name="twitter:image" content="%s">' % E(img, quote=True),
        '<meta name="twitter:image:alt" content="%s">' % E(alt, quote=True),
        '<script type="application/ld+json">\n%s\n</script>' % json_ld(graph_ld(base, base + "/", {
            "@type": "WebPage", "name": HOME_TITLE, "description": HOME_DESC,
            "about": {"@id": base + "/#person"}, "image": img})),
    ])


def fill_markers(path, blocks):
    """Rewrite what sits between <!-- build:NAME --> and <!-- /build:NAME --> in a hand-written page."""
    if not path.is_file():
        return
    text = new = path.read_text(encoding="utf-8")
    for name, block in blocks.items():
        rx = re.compile(r"(<!-- build:%s -->\n).*?(\s*<!-- /build:%s -->)" % (name, name), re.S)
        if not rx.search(new):
            fail("%s: the build:%s markers are missing" % (path.name, name))
        new = rx.sub(lambda m: m.group(1) + block + m.group(2), new, count=1)
    if new != text:
        path.write_text(new, encoding="utf-8")


def write_home(out, items, essays=(), pillars=(), base=""):
    blocks = home_blocks(items, essays, pillars)
    blocks.update({"head": home_head(base), "header": site_header("/"), "menu": site_menu("/"),
                   "footer": site_footer("/")})
    fill_markers(out / "index.html", blocks)
    fill_markers(out / "404.html", {"header": site_header(), "menu": site_menu(), "footer": site_footer()})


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


def sitemap_xml(base, essays, has_creed, extra=()):
    urls = [("/", None)] + [(u, None) for u in ("/philosophy/", "/chimera-creed/") if u in extra]
    urls += [("/writing/", None), ("/about/", None), ("/subscribe/", None)]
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

    man = out / "og" / "manifest.json"
    if man.is_file():
        for k, v in json.loads(man.read_text(encoding="utf-8")).items():
            if (out / "og" / ("%s.jpg" % k)).is_file():
                OG[k] = v.get("alt") or SITE_NAME
    files = sorted(content.glob("*.md")) if content.is_dir() else []
    essays, seen = [], {}
    for f in files:
        # `draft: true` keeps a piece out of every output: no page, list, feed, sitemap, JSON or card.
        # (`status` stays ignored on purpose: a vault status must never hide a published essay.)
        if split_frontmatter(f.read_text(encoding="utf-8"), f)[0].get("draft") is True:
            print("draft, not built: %s" % f.name)
            continue
        e = load_essay(f)
        if e["slug"] in seen:
            fail("duplicate slug %r in %s and %s" % (e["slug"], seen[e["slug"]], f.name))
        seen[e["slug"]] = f.name
        essays.append(e)

    cross_link(essays)
    corpus = quote_corpus(essays)
    for e in essays:
        set_excerpt(e)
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

    # The introduction (/philosophy/) and the Creed overview (/chimera-creed/), then the reading guide that
    # points to them. Each is made only when its source exists.
    phil_src = content.parent / "philosophy.md"
    phil = philosophy_page(base, phil_src, essays, corpus) if phil_src.is_file() else None
    extra = set()
    for folder, page in (("philosophy", phil[0] if phil else None),
                         ("chimera-creed", creed_overview(base, pillars, start, corpus, {e["slug"] for e in essays}) if pillars else None)):
        if page:
            write(out / folder / "index.html", page)
            extra.add("/%s/" % folder)
        elif (out / folder).is_dir():
            shutil.rmtree(out / folder)
    begin_paths = paths(phil[1] if phil else None, pillars, start)
    PHIL_MIN[0] = phil[1] if phil else 0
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

    write(wdir / "index.html", archive_page(base, essays, has_creed, where_to_begin(begin_paths, "archive")))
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

    write_home(out, begin_paths, essays, pillars, base)
    write(out / "about" / "index.html", about_page(base))
    write(out / "subscribe" / "index.html", subscribe_page(base))
    write(out / "feed.xml", feed_xml(base, essays))
    write(out / "sitemap.xml", sitemap_xml(base, essays, has_creed, extra))
    print("built %d essay(s)%s into %s" % (len(essays), " + creed" if has_creed else "", out))


if __name__ == "__main__":
    main()
