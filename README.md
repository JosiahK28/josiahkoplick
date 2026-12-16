# josiahkoplick.com

Josiah Koplick's site: essays, papers and poems, the Chimera Creed, and the Hybrid Right introduction. Plain HTML,
built from markdown by `tools/build.py` and committed; nothing is built on the server.

## Publish

The site is a Cloudflare Worker with static assets, deployed from this repo with `npx wrangler deploy`.
The domain is registered at Namecheap and uses Cloudflare nameservers. `josiahkoplick.com` and `www` are
custom domains on the Worker; `www` is redirected to the bare domain by `worker.js`.

Email forwarding, if wanted, is turned on inside Cloudflare Email Routing. The destination inbox stays there.

## Writing

Essays live on this site. Source is one markdown file per essay in `content/essays/` (empty until the first is added), with YAML frontmatter.
`tools/build.py` turns them into plain HTML that is committed to the repo; nothing is built on the server.

Frontmatter (only these fields are read; anything else, such as `note` or `status`, is ignored and never published):

    ---
    title: Required
    subtitle: Optional
    date: 2026-12-25        # required, YYYY-MM-DD
    updated: 2027-01-03     # optional, shown as "Updated ..."
    slug: optional-slug     # default: from the title
    group: essay            # essay | creed | paper | poem (default essay)
    order: 1                # creed pillars only
    summary: Optional one-line description for the lists, feed and link previews (wins over precis)
    precis: Optional short summary, or put a "## Precis" section at the top of the body
    ---

Obsidian `[[wikilinks]]` become plain text, `![[embeds]]` and `%% comments %%` are dropped, `> [!note] Title` callouts become a quote
with a bold title, a `## Related Notes` section is dropped (it names private vault notes), and a leading `# Title` that repeats
the title is removed (also when a `---` rule sits above it). If the body uses `#` headings (Parts), every body heading moves down
one level so the page keeps a single `<h1>`. Without a `summary` or `precis`, the description is the first paragraph of 12 words or more.
Everything in `content/essays/` is published, except a file with `draft: true`: it is skipped whole (no page, list entry,
search entry, feed item, sitemap URL, JSON or card), and a page it had before is removed. `status` stays ignored on
purpose, so a vault status can never hide a published essay. `content/` and `tools/` are never served (`.assetsignore`).

To publish an essay: put the file in `content/essays/`, run `python3 tools/build.py`, check `git status`, commit the generated files
(`writing/`, `feed.xml`, `sitemap.xml`, and the rest), then `npx wrangler deploy`. Deleting a source file and rebuilding removes its page.
`python3 tools/build.py --content DIR --out DIR` builds somewhere else (for tests). `--content` is the essays folder itself;
`creed.md` is read from its parent. Test build: `python3 tools/build.py --content tools/fixtures/essays --out /tmp/site-test`.
Test essays are in `tools/fixtures/` and must never be built into the repo root.

Presentation added by the build (the source text is never changed): a Creed pillar that opens with its numbered name
(`IV. Discerning Loyalty`) followed by the canonical article gets that article set as a quoted block under the caption
"The article · IV"; essays and papers get a gold opening initial on their first real paragraph; every piece ends with a
short author note taken from the About text (`ABOUT_PARAS`), so it changes when that text does.

The home page (`index.html`) and `404.html` are hand-written, except the blocks between `<!-- build:NAME -->` and
`<!-- /build:NAME -->`, which the build rewrites every time. Home: `head` (title, description, preview card, JSON-LD),
`header`, `menu`, `hero-begin` (the two calls to action), `where-to-begin`, `creed`, `selected` and `footer`. 404:
`header`, `menu` and `footer`. The build stops if a marker is missing. Edit the text around them by hand (the hero,
the story and the letters section); edit what is inside them in `tools/build.py`.

Home page order: header, hero, Where to begin (the reading directory, `section#begin`: the three illustrated paths,
then About and Daybook), the story ("The Reconstruction"), The Chimera Creed, Selected works, Letters from the desk,
footer. The index page's `<body>` has the class `front`; the hero layout rules use it, so the 404 (also `home`)
keeps its own.

Generated: `writing/<slug>/index.html`, `writing/index.html` (archive), `writing/index.json` (all essays; the email send tool reads it),
`writing/latest.json` (newest three; nothing on the site reads it now, kept for outside tools), `writing/search.json`,
`feed.xml` (Atom), `sitemap.xml`, `about/`, `subscribe/`, `philosophy/` (from `content/philosophy.md`) and `chimera-creed/`
(the seven pillars, when there are pillars).
If `content/creed.md` exists the build also makes `/creed/`: `## Pillar name` headings with the canonical text under each; pillar N links to the creed essay with `order: N`. Without that file there is no `/creed/` page and no link to it.
Reading styles are in `css/read.css`; `js/read.js` is the copy-link button, `js/nav.js` the site header's menu (open and close, Escape, focus kept inside, the page behind made inert, focus returned) and the reading-progress line, `js/theme.js` the parchment page
(saved in `localStorage` as `read-theme`, applied in `<head>` so there is no flash), `js/signup.js` sends every signup form
without leaving the page (it falls back to a normal form post without JavaScript), and `js/subscribe.js` shows the `?status=` messages.

## How it runs

Cloudflare Workers with static assets (`wrangler.jsonc`). Files are served as-is. `worker.js` only answers
paths that are not files. The email list endpoints are under `/api/`. (`js/essays.js` is no longer loaded by any page; it stays so
an old cached home page still finds it.) `.assetsignore` keeps the Worker, config and README
off the public site. `worker.js` also adds security headers (CSP, HSTS, nosniff, referrer and permissions policies; the CSP also allows Cloudflare Web Analytics)
to every response; the CSP allows only this site's own scripts, styles, fonts and images, so any new
external resource must be added there. Fonts are self-hosted in `fonts/` (latin subset), with no calls to Google.

Link previews: `og/<slug>.jpg` (one 1200×630 card per piece, plus `home`, `philosophy` and `chimera-creed`), made by
`tools/og.mjs`; `og.png` is the fallback. `DESIGN.md` is the full design system (colors, type, components, motion, voice) for making anything else in this style.

Every request runs through `worker.js` first (`run_worker_first`), so `www.` gets a 308 to the bare domain.
Any address that is not a file gets `404.html`, styled like the index, with a real 404 status.

## Backups

`backup/forge-2026-11-17` is the site exactly as it was before the essays, preview card and Worker were
added. To go back, point `main` at that branch, or deploy it directly.

## Maintenance guide

Every change below ends the same way: `python3 tools/build.py`, look at `git status` and the pages, commit, deploy.
All the settings named here are near the top of `tools/build.py` unless another file is given.

**Publish an essay, paper or poem.** Add `content/essays/<name>.md` with the frontmatter above. `group: essay`, `paper`
or `poem` decides its section in the archive; a Creed pillar is `group: creed` with `order: 1` to `7`. Then make its
preview card (below) and rebuild. While Josiah's vault is the source (the Serpent and the Creed), change the vault and
run the prep script on the laptop (`~/reports/publish-2026-12-07/prep-site-content.py`); its own meta table sets the
frontmatter, so a title changed only here is undone by the next run.

**Set the featured piece.** `START_SLUG` is the piece the home page and the Where-to-begin guides call the full argument.
The archive's lead is always the newest piece.

**Change excerpts or Selected works.** `SELECTED` lists the slugs shown under Selected works on the home page, in order.
`EXCERPTS` maps a slug to its excerpt sentences. Each sentence must appear word for word in that piece (body or précis)
or the build stops, so an excerpt can never misquote. Keep it between 25 and 45 words.

**Edit subscription copy.** `SIGNUP_HEAD`, `SIGNUP_DESC` and `SIGNUP_NOTE`. The Worker stores `CONSENT_TEXT`
(`worker.js`) with every signup as the consent record: keep the note and that sentence saying the same thing.
The messages after sending are in `js/signup.js`.

**Edit navigation.** One header, menu and footer on every page (`site_header`, `site_menu`, `site_footer`):
- `MENU_LINKS`: the numbered menu (I. Home to VII. Subscribe) and the footer links (`FOOT_LINKS` is the same list).
- `BAR_LINKS`: the links shown in the header itself. Writing and Philosophy always show; those with class `sb-x`
  show only from 64rem (1024px), where the menu button gives way to a full row of links.
- `PROFILES` (except Substack) plus RSS: the "Elsewhere" line in the menu and footer. `PROFILES` is also the person's
  `sameAs` in the JSON-LD: list only real, verified profiles.
- Without JavaScript the Menu control is a plain link to the footer, which carries every link.
The home page's directory is built (`home_begin`): the three paths from `paths()`, then `HOME_ALSO` (About and
Daybook). The 404 page has its own doors, hand-written in `404.html` (`nav#places`).

**Artwork.** `art/` holds Josiah's engravings, served exactly as supplied (WebP, never recompressed; these files are
the source copies): `hybrid-right-384`, `chimera-creed-384` and `serpent-and-dove-384` (square, the three paths in
Where to begin) and `absurdity-of-life-1200` and `where-the-left-begins-1200` (3:1 panoramas, the Selected works
covers). `ART_IMG` in `tools/build.py` maps each path kind or slug to its file and size; a selected work with no
entry gets its first letter as a cover. Each picture belongs to one work: do not reuse one for another. The images sit
beside or above their linked title, so their alt text is empty. The squares are drawn with `mix-blend-mode: lighten`
on the directory's `--plate` colour, so their black ground disappears into it: keep that plate opaque, or the black
squares show. A new panorama should be 1200 x 400.

The same engravings head their own publication pages: `PAGE_ART` in `tools/build.py` maps an essay slug to its picture, its kind and its alt text, and `page_art()` places it under the title, metadata and reading-mode toggle, before the opening. A `plate` (the panoramas) runs the full width of the reading column at its 3:1 shape; an `emblem` (the square) is a small centred plate. Here the picture stands on its own, so it carries real alt text. Both keep their `width` and `height`, so nothing shifts as they load, and both stay dark in parchment mode (only the edge changes).

**Edit the introduction (`/philosophy/`).** `content/philosophy.md`. Every paragraph and list item must be quoted word
for word from a published piece, with a `Source:` line; the build checks each one against the essays and About and stops
on any that is not found. The order figure and the further-reading marker are written into the file.

**Edit About.** `ABOUT_PARAS` is the text (Josiah's own words); `ABOUT_PARTS` groups the paragraphs into sections and
names them. The build stops if a paragraph is left out of every section.

**Titles and descriptions.** `HOME_TITLE`, `HOME_DESC` and `TAGLINE`; each page's are set where the page is built.

**Make the preview cards.** After adding or renaming a piece:

    python3 tools/build.py && node tools/og.mjs && python3 tools/build.py

`og.mjs` needs Playwright (any Chromium). It redraws only cards whose text changed, removes cards for pieces that are
gone, and writes `og/manifest.json` (alt text; not served). The second build points the pages at the new cards.
Change `TEMPLATE_V` in `og.mjs` after changing the card design, so every card is redrawn.

**Cache versions.** After editing a stylesheet or script, raise its number (`CSS_STYLE_V`, `CSS_READ_V`, `JS_*_V`) and the
matching `?v=` in the hand-written `index.html` and `404.html`.

**Checks before deploying.** `python3 tools/build.py --content tools/fixtures/essays --out /tmp/site-test` (the build on
test essays), `bash tools/test_email_flow.sh` (the signup flow against a local Worker and a throwaway database; it sends
no mail), and a look at the home page, an essay and the archive at phone and desktop width.
