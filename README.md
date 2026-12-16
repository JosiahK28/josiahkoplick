# josiahkoplick.com

House index for Josiah Koplick. One page, plain HTML. The Hidden Forge stays on its own site.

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
Everything in `content/essays/` is published: the build ignores `status: draft`.

To publish an essay: put the file in `content/essays/`, run `python3 tools/build.py`, check `git status`, commit the generated files
(`writing/`, `feed.xml`, `sitemap.xml`, and the rest), then `npx wrangler deploy`. Deleting a source file and rebuilding removes its page.
`python3 tools/build.py --content DIR --out DIR` builds somewhere else (for tests). `--content` is the essays folder itself;
`creed.md` is read from its parent. Test build: `python3 tools/build.py --content tools/fixtures/essays --out /tmp/site-test`.
Test essays are in `tools/fixtures/` and must never be built into the repo root.

Presentation added by the build (the source text is never changed): a Creed pillar that opens with its numbered name
(`IV. Discerning Loyalty`) followed by the canonical article gets that article set as a quoted block under the caption
"The article · IV"; essays and papers get a gold opening initial on their first real paragraph; every piece ends with a
short author note taken from the About text (`ABOUT_PARAS`), so it changes when that text does.

The home page is hand-written, except the Chimera Creed list between `<!-- creed:start -->` and `<!-- creed:end -->` in
`index.html`, which the build rewrites from the pillars. The home page's "Latest from the desk" (`writing/latest.json`)
leaves the pillars out, since they have that list of their own.

Generated: `writing/<slug>/index.html`, `writing/index.html` (archive), `writing/index.json` (all essays; the email send tool reads it),
`writing/latest.json` (newest three, read by the home page), `feed.xml` (Atom), `sitemap.xml`, `about/` and `subscribe/`.
If `content/creed.md` exists the build also makes `/creed/`: `## Pillar name` headings with the canonical text under each; pillar N links to the creed essay with `order: N`. Without that file there is no `/creed/` page and no link to it.
Reading styles are in `css/read.css`; `js/read.js` is the copy-link button and `js/subscribe.js` shows the `?status=` messages.

## How it runs

Cloudflare Workers with static assets (`wrangler.jsonc`). Files are served as-is. `worker.js` only answers
paths that are not files. The email list endpoints are under `/api/`. `js/essays.js` fills the "Latest from the desk" section
from `/writing/latest.json`. If it is empty or fails, the section stays hidden. `.assetsignore` keeps the Worker, config and README
off the public site. `worker.js` also adds security headers (CSP, HSTS, nosniff, referrer and permissions policies; the CSP also allows Cloudflare Web Analytics)
to every response; the CSP allows only this site's own scripts, styles, fonts and images, so any new
external resource must be added there. Fonts are self-hosted in `fonts/` (latin subset), with no calls to Google.

`og.png` is the 1200×630 card shown when the link is shared. `DESIGN.md` is the full design system (colors, type, components, motion, voice) for making anything else in this style.

Every request runs through `worker.js` first (`run_worker_first`), so `www.` gets a 308 to the bare domain.
Any address that is not a file gets `404.html`, styled like the index, with a real 404 status.

## Backups

`backup/forge-2026-11-17` is the site exactly as it was before the essays, preview card and Worker were
added. To go back, point `main` at that branch, or deploy it directly.
