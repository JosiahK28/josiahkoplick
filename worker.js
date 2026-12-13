/* josiahkoplick.com Worker.
   Every request passes through here first (run_worker_first), so www can be
   sent to the bare domain. Everything else goes to the static files, plus the
   email list (data in Cloudflare D1, binding DB; mail through Resend):
     POST /api/subscribe     form or JSON {email, website (honeypot), source}
     GET  /api/confirm       ?token=...  confirms the address
     GET  /api/unsubscribe   ?t=...      only redirects to the "leave" page; never unsubscribes
     GET  /subscribe/?status=...         the status message filled in on the server (works without JS)
     POST /api/unsubscribe   t=...       unsubscribes (also RFC 8058 one-click, token in the query)
   Every response also gets the security headers below. */

import confirmHtml from "./tools/emails/confirm.html";
import confirmTxt from "./tools/emails/confirm.txt";

const SECURITY = {
  "content-security-policy":
    "default-src 'self'; script-src 'self' https://static.cloudflareinsights.com; style-src 'self'; img-src 'self' data:; font-src 'self'; " +
    "connect-src 'self' https://cloudflareinsights.com; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
  "strict-transport-security": "max-age=31536000; includeSubDomains",
  "x-content-type-options": "nosniff",
  "referrer-policy": "strict-origin-when-cross-origin",
  "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
  "cross-origin-opener-policy": "same-origin",
};

// The sentence stored with every signup as the Spam Act consent record. The signup form should show the same words.
const CONSENT_TEXT =
  "One email from Josiah Koplick when a new essay goes up. Nothing else. Unsubscribe any time."; // must match the signup-note shown under every form (index.html, tools/build.py)

const DEFAULT_FROM = "Josiah Koplick <letters@josiahkoplick.com>";
const CONFIRM_TTL = 7 * 24 * 3600;
const RESEND_COOLDOWN = 60; // seconds before a pending address is mailed another confirm link
const RATE_MAX = 20; // signups per IP hash (IPv6: per /64) per hour
const ADDR_MAX = 3; // confirmation emails per address per 24 hours (Gmail dots and +tags count as one address)
const GLOBAL_MAX = 60; // confirmation emails per hour across the whole site: a ceiling on abuse of the form
const MAX_BODY = 8192;

function secure(res) {
  const out = new Response(res.body, res);
  for (const [k, v] of Object.entries(SECURITY)) out.headers.set(k, v);
  return out;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.hostname.startsWith("www.")) {
      url.hostname = url.hostname.slice(4);
      return secure(Response.redirect(url.toString(), 308)); // 308 keeps a POST a POST
    }
    if (url.pathname === "/api" || url.pathname.startsWith("/api/")) {
      return secure(await api(request, env, url, ctx));
    }
    if (url.pathname === "/subscribe/" && url.searchParams.has("status")) {
      return secure(await statusPage(request, env, url));
    }
    return secure(await env.ASSETS.fetch(request));
  },
};

/* ---------- API ---------- */

async function api(request, env, url, ctx) {
  const routes = {
    "/api/subscribe": { POST: subscribe },
    "/api/confirm": { GET: confirm },
    "/api/unsubscribe": { GET: unsubscribeGet, POST: unsubscribePost },
  };
  const route = routes[url.pathname];
  if (!route) return json({ error: "not_found" }, 404);
  let method = request.method;
  if (method === "HEAD" && route.GET) method = "GET"; // handlers must not change data on HEAD (see confirm)
  const handler = route[method];
  if (!handler) return json({ error: "method_not_allowed" }, 405, { allow: Object.keys(route).join(", ") });
  try {
    return await handler(request, env, url, ctx);
  } catch (e) {
    console.error("api error", url.pathname, e && e.message);
    return wantsJson(request) ? json({ error: "server_error" }, 500) : redirect(env, "/subscribe/?status=error");
  }
}

async function subscribe(request, env, url, ctx) {
  const asJson = wantsJson(request);
  const done = (status, code = 200, extra = {}) =>
    asJson ? json({ ok: status === "check", status, ...extra }, code) : redirect(env, `/subscribe/?status=${status}`);

  // Only the site's own forms may sign someone up (browsers always send Sec-Fetch-Site; scripts and curl do not).
  const fetchSite = request.headers.get("sec-fetch-site");
  if (fetchSite && fetchSite !== "same-origin" && fetchSite !== "none") return done("error", 403);

  const body = await readBody(request);
  if (body === null) return done("error", 400);

  // Honeypot: bots fill it. Pretend success and store nothing.
  if (String(body.website || "").trim() !== "") return done("check");

  const email = cleanEmail(body.email);
  if (!email) return done("invalid", 400);

  if (!(await underRateLimit(request, env))) return done("error", 429);

  const source = cleanSource(body.source);
  const site = siteUrl(env, url);
  // Everything that depends on whether the address is already on the list (database lookup, write, email)
  // runs after the reply has gone, so the reply looks and takes the same for every address: nobody can
  // learn who is subscribed from the answer or its timing.
  const work = signupWork(env, email, source, site).catch((e) => console.error("signup error", e && e.message));
  if (ctx && ctx.waitUntil) ctx.waitUntil(work);
  else await work;
  return done("check");
}

async function signupWork(env, email, source, site) {
  const now = Math.floor(Date.now() / 1000);
  const existing = await env.DB.prepare("SELECT id, status, confirm_sent_at, confirm_expires_at FROM subscribers WHERE email = ?").bind(email).first();

  // Already confirmed: send nothing.
  if (existing && existing.status === "confirmed") return;
  // Pending and a link went out a moment ago: do not mail again.
  if (existing && existing.status === "pending" && existing.confirm_sent_at && now - existing.confirm_sent_at < RESEND_COOLDOWN) return;
  // Caps on confirmation mail, so the form cannot be used to flood someone's inbox or burn the sending quota.
  if (!(await mailAllowed(env, email))) return;

  // A repeat signup while a link is still live sends that same link again, so an older email in the
  // reader's inbox (Gmail shows them together) still works. Only a lapsed or cleared link is replaced.
  const live = existing && existing.status === "pending" && existing.confirm_expires_at > now + 3600;
  const expires = live ? existing.confirm_expires_at : now + CONFIRM_TTL;
  const token = await confirmToken(env, email, expires);
  const hash = await sha256Hex(token);
  if (existing) {
    await env.DB.prepare(
      "UPDATE subscribers SET status = 'pending', confirm_token_hash = ?, confirm_expires_at = ?, confirm_sent_at = ?, " +
        "source = ?, consent_text = ?, created_at = ?, unsubscribed_at = NULL WHERE id = ?"
    ).bind(hash, expires, now, source, CONSENT_TEXT, now, existing.id).run();
  } else {
    await env.DB.prepare(
      "INSERT INTO subscribers (email, status, confirm_token_hash, confirm_expires_at, confirm_sent_at, unsub_token, source, created_at, consent_text) " +
        "VALUES (?, 'pending', ?, ?, ?, ?, ?, ?, ?)"
    ).bind(email, hash, expires, now, randomToken(), source, now, CONSENT_TEXT).run();
  }

  const link = `${site}/api/confirm?token=${token}`;
  const sent = await sendMail(env, {
    to: email,
    subject: "Confirm your subscription",
    text: render(confirmTxt, { confirm_url: link, site_url: site }, false),
    html: render(confirmHtml, { confirm_url: link, site_url: site }, true),
  });
  if (!sent) console.error("confirm email not sent");
}

async function confirm(request, env, url) {
  const token = url.searchParams.get("token") || "";
  if (!/^[A-Za-z0-9_-]{20,128}$/.test(token)) return redirect(env, "/subscribe/?status=invalid");
  if (request.method === "HEAD") return redirect(env, "/subscribe/?status=confirmed");
  const hash = await sha256Hex(token);
  const now = Math.floor(Date.now() / 1000);
  const row = await env.DB.prepare("SELECT id, status, confirm_expires_at FROM subscribers WHERE confirm_token_hash = ?").bind(hash).first();
  if (!row || !row.confirm_expires_at || row.confirm_expires_at < now) return redirect(env, "/subscribe/?status=invalid");
  if (row.status !== "confirmed") {
    await env.DB.prepare(
      // The token stays valid until it expires: mail scanners open links first, and the reader's own click
      // must still land on "confirmed". Unsubscribing clears it, so an old link cannot re-confirm.
      "UPDATE subscribers SET status = 'confirmed', confirmed_at = ?, unsubscribed_at = NULL WHERE id = ?"
    ).bind(now, row.id).run();
  }
  return redirect(env, "/subscribe/?status=confirmed");
}

// Link scanners fetch every link in an email, so a GET must never unsubscribe anyone.
async function unsubscribeGet(request, env, url) {
  const t = url.searchParams.get("t") || "";
  if (!validUnsubToken(t)) return redirect(env, "/subscribe/?status=invalid");
  return redirect(env, `/subscribe/?status=leave&t=${encodeURIComponent(t)}`);
}

async function unsubscribePost(request, env, url) {
  const body = (await readBody(request)) || {};
  const oneClick = body["List-Unsubscribe"] === "One-Click";
  const t = String(body.t || url.searchParams.get("t") || "");
  if (!validUnsubToken(t)) return oneClick || wantsJson(request) ? json({ error: "invalid" }, 400) : redirect(env, "/subscribe/?status=invalid");
  const now = Math.floor(Date.now() / 1000);
  await env.DB.prepare(
    "UPDATE subscribers SET status = 'unsubscribed', unsubscribed_at = ?, confirm_token_hash = NULL, confirm_expires_at = NULL " +
      "WHERE unsub_token = ? AND status != 'unsubscribed'"
  ).bind(now, t).run();
  if (oneClick || wantsJson(request)) return json({ ok: true }, 200);
  return redirect(env, "/subscribe/?status=left");
}

/* ---------- helpers ---------- */

function json(obj, status = 200, headers = {}) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...headers },
  });
}

function redirect(env, path) {
  return new Response(null, { status: 303, headers: { location: path, "cache-control": "no-store" } });
}

function wantsJson(request) {
  return (request.headers.get("accept") || "").includes("application/json");
}

async function readBody(request) {
  const text = await request.text();
  if (text.length > MAX_BODY) return null;
  const type = (request.headers.get("content-type") || "").toLowerCase();
  if (type.includes("application/json")) {
    try {
      const v = JSON.parse(text);
      return v && typeof v === "object" && !Array.isArray(v) ? v : null;
    } catch (e) {
      return null;
    }
  }
  return Object.fromEntries(new URLSearchParams(text));
}

function cleanEmail(v) {
  if (typeof v !== "string") return "";
  const e = v.trim().toLowerCase();
  if (e.length < 6 || e.length > 254) return "";
  if (/[\s<>,;"()\\]/.test(e)) return "";
  const m = e.match(/^([^@]{1,64})@([^@]+)$/);
  if (!m) return "";
  const domain = m[2];
  if (!/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(domain) || /(^|\.)-|-(\.|$)/.test(domain)) return "";
  if (m[1].startsWith(".") || m[1].endsWith(".") || m[1].includes("..")) return "";
  return e;
}

function cleanSource(v) {
  return typeof v === "string" && /^\/(?!\/)[A-Za-z0-9\/_\-.]{0,199}$/.test(v) ? v : "";
}

function validUnsubToken(t) {
  return /^[A-Za-z0-9_-]{20,128}$/.test(t);
}

function siteUrl(env, url) {
  return String(env.SITE_URL || url.origin).replace(/\/+$/, "");
}

function b64url(bytes) {
  let s = "";
  for (const b of new Uint8Array(bytes)) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function randomToken() {
  return b64url(crypto.getRandomValues(new Uint8Array(32)));
}

// The confirm token for one address and one expiry time: the same inputs always give the same link, so a
// repeat signup can resend it. Keyed with the IP_SALT secret, so nobody can work it out from the address.
// Without the secret it falls back to a random token (each email then replaces the last link).
async function confirmToken(env, email, expires) {
  if (!env.IP_SALT) return randomToken();
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(env.IP_SALT),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return b64url(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`confirm\n${email}\n${expires}`)));
}

async function sha256Hex(s) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function salt(env) {
  return env.IP_SALT || "josiahkoplick-letters";
}

// IPv4 as is; IPv6 cut to its /64, because one connection usually holds a whole /64.
function ipBucket(ip) {
  if (!ip.includes(":")) return ip;
  let [head, tail] = ip.split("::");
  const h = head ? head.split(":") : [];
  const t = tail !== undefined ? (tail ? tail.split(":") : []) : [];
  const full = tail !== undefined ? [...h, ...Array(Math.max(0, 8 - h.length - t.length)).fill("0"), ...t] : h;
  return full.slice(0, 4).map((g) => (g || "0").toLowerCase().replace(/^0+(?=.)/, "")).join(":") + "::/64";
}

// One address however it is spelled: case, Gmail dots and "+tag" all reach the same inbox.
function canonicalEmail(email) {
  let [local, domain] = email.split("@");
  local = local.split("+")[0];
  if (domain === "gmail.com" || domain === "googlemail.com") {
    local = local.replace(/\./g, "");
    domain = "gmail.com";
  }
  return `${local}@${domain}`;
}

function hourNow() {
  return Math.floor(Date.now() / 3600000);
}

async function countSince(env, key, fromWindow) {
  const row = await env.DB.prepare("SELECT COALESCE(SUM(count), 0) AS n FROM rate_limits WHERE key = ? AND window >= ?")
    .bind(key, fromWindow).first();
  return row ? row.n : 0;
}

async function bump(env, key, window) {
  await env.DB.prepare(
    "INSERT INTO rate_limits (key, window, count) VALUES (?, ?, 1) ON CONFLICT (key, window) DO UPDATE SET count = count + 1"
  ).bind(key, window).run();
}

async function underRateLimit(request, env) {
  const ip = request.headers.get("cf-connecting-ip") || "unknown";
  if (!env.IP_SALT) console.warn("IP_SALT is not set: rate-limit keys use a public default salt (EMAIL.md step 5)");
  const key = (await sha256Hex(`${salt(env)}|${ipBucket(ip)}`)).slice(0, 32);
  const hour = hourNow();
  // Over the limit: refuse without writing, so a flood cannot also run up database writes.
  if ((await countSince(env, key, hour)) >= RATE_MAX) return false;
  await bump(env, key, hour);
  // Tidy old windows now and then (address counts look back 24 hours).
  if (Math.random() < 0.02) await env.DB.prepare("DELETE FROM rate_limits WHERE window < ?").bind(hour - 25).run();
  return true;
}

async function mailAllowed(env, email) {
  const hour = hourNow();
  if ((await countSince(env, "global", hour)) >= GLOBAL_MAX) {
    console.warn("confirmation mail ceiling reached this hour");
    return false;
  }
  const addrKey = "addr:" + (await sha256Hex(`${salt(env)}|${canonicalEmail(email)}`)).slice(0, 32);
  if ((await countSince(env, addrKey, hour - 23)) >= ADDR_MAX) return false;
  await bump(env, "global", hour);
  await bump(env, addrKey, hour);
  return true;
}

// {{name}} placeholders. HTML templates get escaped values.
function render(tpl, vars, html) {
  return tpl.replace(/\{\{(\w+)\}\}/g, (_, k) => {
    const v = String(vars[k] ?? "");
    return html ? v.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;") : v;
  });
}

// Resend HTTP API. With no RESEND_API_KEY the email is printed instead of sent, but only on a localhost
// SITE_URL (local dev and tests). On the real site a missing key is an error: never print addresses or links
// to the production logs, and never tell a reader to check an inbox nothing was sent to.
async function sendMail(env, { to, subject, text, html }) {
  const from = env.MAIL_FROM || DEFAULT_FROM;
  if (!env.RESEND_API_KEY) {
    if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(String(env.SITE_URL || ""))) {
      console.error("RESEND_API_KEY is not set: email not sent");
      return false;
    }
    console.log(`[dev mail] no RESEND_API_KEY, not sending.\nFrom: ${from}\nTo: ${to}\nSubject: ${subject}\n\n${text}\n[end dev mail]`);
    return true;
  }
  const res = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: { authorization: `Bearer ${env.RESEND_API_KEY}`, "content-type": "application/json" },
    body: JSON.stringify({ from, to: [to], subject, text, html }),
  });
  if (!res.ok) {
    console.error("resend error", res.status, (await res.text()).slice(0, 300));
    return false;
  }
  return true;
}

/* /subscribe/?status=...: show the matching message (and, for status=leave, the unsubscribe form with its
   token) on the server, so the page works without JavaScript. js/subscribe.js does the same in the browser.
   Nothing changes until the reader presses a button (POST). */
const STATUSES = ["check", "confirmed", "invalid", "left", "error"];

async function statusPage(request, env, url) {
  const res = await env.ASSETS.fetch(request);
  if (!res.ok) return res;
  const status = url.searchParams.get("status") || "";
  const unhide = { element(el) { el.removeAttribute("hidden"); } };
  const hide = { element(el) { el.setAttribute("hidden", ""); } };
  const drop = { element(el) { el.remove(); } };
  if (status === "leave") {
    const t = url.searchParams.get("t") || "";
    if (!validUnsubToken(t)) return res;
    const out = new HTMLRewriter()
      .on("form[data-leave]", unhide)
      .on('form[data-leave] input[name="t"]', { element(el) { el.setAttribute("value", t); } })
      .on("[data-signup]", hide)
      .on("[data-neutral]", hide)
      .on("noscript", drop)
      .transform(res);
    // The page carries the reader's unsubscribe token: never cache it anywhere.
    const r = new Response(out.body, out);
    r.headers.set("cache-control", "private, no-store");
    return r;
  }
  if (!STATUSES.includes(status)) return res;
  const rw = new HTMLRewriter()
    .on(`[data-status="${status}"]`, unhide)
    .on("[data-neutral]", hide)
    .on("noscript", drop);
  // Once confirmed or unsubscribed there is nothing left to fill in.
  if (status === "confirmed" || status === "left") rw.on("[data-signup]", hide);
  return rw.transform(res);
}
