#!/usr/bin/env node
/* Social preview cards (1200 x 630) for every publication, the introduction, the Creed and the home page.
   Reads writing/index.json (written by tools/build.py), renders each card with the site's own fonts in
   headless Chromium (Playwright), and writes og/<slug>.jpg. A card is redrawn only when its words or this
   template change (og/manifest.json keeps a fingerprint of each).

     python3 tools/build.py && node tools/og.mjs && python3 tools/build.py

   The second build picks the new cards up in each page's og:image and twitter:image. Run from anywhere. */
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync, mkdirSync, existsSync, readdirSync, unlinkSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = join(root, "og");
const TEMPLATE_V = "3";

let chromium;
try { ({ chromium } = require("playwright")); }
catch { console.error("og.mjs: needs Playwright (npm i -g playwright, or run where it is installed)"); process.exit(1); }

const ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"];
const KIND = { essay: "Essay", paper: "Paper", poem: "Poem", creed: "The Chimera Creed" };

function cards() {
  const rows = JSON.parse(readFileSync(join(root, "writing", "index.json"), "utf8"));
  const list = rows.map((r) => {
    if (r.group === "creed") {
      const m = r.title.match(/^Chimera Creed\s+([IVXLC]+)\s*:\s*(.+)$/);
      return { slug: r.slug, kicker: m ? `The Chimera Creed · Pillar ${m[1]}` : KIND.creed,
               title: m ? m[2] : r.title, sub: "" };
    }
    return { slug: r.slug, kicker: KIND[r.group] || "Writing", title: r.title,
             sub: r.subtitle && r.subtitle.length <= 60 ? r.subtitle : "" };
  });
  if (existsSync(join(root, "philosophy", "index.html")))
    list.push({ slug: "philosophy", kicker: "Philosophy", title: "The Hybrid Right",
                sub: "A philosophy of faith, power and reconstruction." });
  if (existsSync(join(root, "chimera-creed", "index.html")))
    list.push({ slug: "chimera-creed", kicker: "Seven pillars", title: "The Chimera Creed",
                sub: "Seven principles of reconstruction." });
  list.push({ slug: "home", kicker: "Josiah Noel Koplick", title: "How does a man govern himself when the world around him will not?",
              sub: "Essays on faith, power, virtue and the reconstruction of the individual.", home: true });
  return list;
}

const end = (s) => (/[.?!]$/.test(s) ? s : s + ".");
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
/* Fonts go in as data URLs: a page set from a string may not load file:// fonts. */
const font = (f) => "data:font/woff2;base64," + readFileSync(join(root, "fonts", f)).toString("base64");

function page(c) {
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@font-face { font-family: Fraunces; src: url(${font("fraunces-normal.woff2")}) format("woff2"); font-weight: 100 900; }
@font-face { font-family: Fraunces; src: url(${font("fraunces-italic.woff2")}) format("woff2"); font-weight: 100 900; font-style: italic; }
@font-face { font-family: Source; src: url(${font("source-serif-4-italic.woff2")}) format("woff2"); font-weight: 200 900; font-style: italic; }
@font-face { font-family: Mono; src: url(${font("jetbrains-mono-normal.woff2")}) format("woff2"); font-weight: 100 800; }
* { box-sizing: border-box; margin: 0; }
html, body { width: 1200px; height: 630px; }
body { position: relative; overflow: hidden; color: #ece2c6; font-family: Fraunces, Georgia, serif;
  background: radial-gradient(ellipse 70% 60% at 18% 8%, rgba(184,137,74,0.13), transparent 60%),
              radial-gradient(ellipse 80% 70% at 85% 110%, rgba(122,36,32,0.38), transparent 60%), #100e0b; }
.frame { position: absolute; inset: 22px; border: 1px solid rgba(184,137,74,0.28); }
.frame::before { content: ""; position: absolute; inset: 6px; border: 1px solid rgba(58,53,42,0.8); }
.c { position: absolute; width: 30px; height: 30px; border: 0 solid #d9a45c; }
.c.tl { top: -1px; left: -1px; border-top-width: 1px; border-left-width: 1px; }
.c.tr { top: -1px; right: -1px; border-top-width: 1px; border-right-width: 1px; }
.c.bl { bottom: -1px; left: -1px; border-bottom-width: 1px; border-left-width: 1px; }
.c.br { bottom: -1px; right: -1px; border-bottom-width: 1px; border-right-width: 1px; }
.seal { position: absolute; right: 92px; top: 78px; width: 132px; height: 132px; }
.seal circle { fill: none; stroke: #b8894a; stroke-width: 1.2; opacity: 0.65; }
.seal text { font-family: Fraunces; font-style: italic; font-weight: 500; font-size: 60px; text-anchor: middle;
  dominant-baseline: central; letter-spacing: -0.04em; fill: url(#g); }
.body { position: absolute; left: 96px; right: ${c.home ? 96 : 280}px; top: 92px; bottom: 172px;
  display: flex; flex-direction: column; justify-content: center; }
.kicker { display: flex; align-items: center; gap: 18px; color: #d9a45c; font: 400 20px Mono, monospace;
  letter-spacing: 0.24em; text-transform: uppercase; margin-bottom: 26px; }
.kicker::after { content: ""; width: 60px; height: 1px; background: #b8894a; opacity: 0.7; }
h1 { font-weight: 400; font-variation-settings: "opsz" 144; letter-spacing: -0.03em; line-height: 1.02;
  text-wrap: balance; color: #ece2c6; ${c.home ? "font-style: italic; font-weight: 300; letter-spacing: -0.012em;" : ""} }
.sub { margin-top: 22px; padding-left: 20px; border-left: 1px solid #b8894a; color: #c3b596;
  font: italic 400 30px/1.3 Source, Georgia, serif; text-wrap: balance; max-width: 820px; }
.foot { position: absolute; left: 96px; right: 96px; bottom: 74px; display: flex; justify-content: space-between;
  align-items: baseline; }
.by { font-family: Fraunces; font-size: 34px; font-variation-settings: "opsz" 48; color: #ece2c6; letter-spacing: -0.01em; }
.by em { color: #d9a45c; font-weight: 300; }
.url { font: 400 19px Mono, monospace; letter-spacing: 0.2em; color: #d9a45c; text-transform: uppercase; }
.rule { position: absolute; left: 96px; right: 96px; bottom: 132px; height: 1px;
  background: linear-gradient(90deg, #d9a45c, #3a352a 55%, transparent); }
</style></head><body>
<div class="frame"><span class="c tl"></span><span class="c tr"></span><span class="c bl"></span><span class="c br"></span></div>
${c.home ? "" : `<svg class="seal" viewBox="0 0 200 200"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#fff1cf"/><stop offset="0.45" stop-color="#d9a45c"/><stop offset="1" stop-color="#7a4a1e"/></linearGradient></defs>
<circle cx="100" cy="100" r="97"/><circle cx="100" cy="100" r="64"/><text x="100" y="100">JK</text></svg>`}
<div class="body"><p class="kicker">${esc(c.kicker)}</p><h1 id="t">${esc(c.title)}</h1>${c.sub ? `<p class="sub">${esc(c.sub)}</p>` : ""}</div>
<div class="rule"></div>
<div class="foot"><span class="by">Josiah <em>Koplick</em></span><span class="url">josiahkoplick.com</span></div>
</body></html>`;
}

/* The title takes the largest size, from 104px down, at which it fits its box in at most three lines. */
async function fit(p, c) {
  await p.evaluate(({ home }) => {
    const h = document.getElementById("t"), body = document.querySelector(".body");
    let size = home ? 76 : 104;
    const lineMax = 3;
    for (; size > 40; size -= 2) {
      h.style.fontSize = size + "px";
      const lines = Math.round(h.getBoundingClientRect().height / (size * 1.02));
      if (lines <= lineMax && body.scrollHeight <= body.clientHeight) break;
    }
  }, { home: !!c.home });
}

const list = cards();
mkdirSync(out, { recursive: true });
const manPath = join(out, "manifest.json");
const manifest = existsSync(manPath) ? JSON.parse(readFileSync(manPath, "utf8")) : {};
const next = {};
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
const p = await ctx.newPage();
let made = 0;
for (const c of list) {
  const key = createHash("sha256").update(TEMPLATE_V + JSON.stringify(c)).digest("hex").slice(0, 16);
  const file = join(out, c.slug + ".jpg");
  next[c.slug] = { key, alt: `${c.kicker}: ${end(c.title)}${c.sub ? " " + end(c.sub) : ""} By Josiah Koplick.` };
  if (manifest[c.slug] && manifest[c.slug].key === key && existsSync(file)) continue;
  await p.setContent(page(c), { waitUntil: "load" });
  await p.evaluate(async () => { await document.fonts.ready; });
  const ok = await p.evaluate(() => document.fonts.check('400 40px Fraunces') && [...document.fonts].every((f) => f.status !== "error"));
  if (!ok) { console.error("og.mjs: the site fonts did not load for " + c.slug); process.exit(1); }
  await fit(p, c);
  await p.screenshot({ path: file, type: "jpeg", quality: 90 });
  made++;
}
await browser.close();
for (const f of readdirSync(out)) {
  const slug = f.replace(/\.(png|jpg)$/, "");
  if (f !== "manifest.json" && (f.endsWith(".png") || !next[slug])) { unlinkSync(join(out, f)); console.log("removed og/" + f); }
}
writeFileSync(manPath, JSON.stringify(next, null, 2) + "\n");
console.log(`og: ${made} card(s) drawn, ${list.length - made} unchanged, in ${out}`);
