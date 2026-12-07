#!/usr/bin/env python3
"""Email one essay to the confirmed list. Stdlib only; wrangler is run through npx.

  python3 tools/send.py <slug>                         dry run: subject, recipient count, preview file
  python3 tools/send.py <slug> --to me@example.com     send one test email (needs RESEND_API_KEY)
  python3 tools/send.py <slug> --send                  send to every confirmed subscriber (asks you to type the slug)

The essay comes from writing/index.json. RESEND_API_KEY is read from the environment only.
Testing: add --local to use the local database; RESEND_API_URL points the sender at a fake server.
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EMAILS = ROOT / "tools" / "emails"
DB = "josiahkoplick-letters"
BATCH = 100
DEFAULT_FROM = "Josiah Koplick <letters@josiahkoplick.com>"
SITE = os.environ.get("SITE_URL", "https://josiahkoplick.com").rstrip("/")
REPLY_TO = "letters@josiahkoplick.com"  # the Spam Act contact line in every email; replies reach Josiah through Email Routing
API = os.environ.get("RESEND_API_URL", "https://api.resend.com").rstrip("/")


def die(msg, code=1):
    print(f"\nSTOP: {msg}", file=sys.stderr)
    sys.exit(code)


def sql_str(s):
    return "'" + str(s).replace("'", "''") + "'"


def d1(args, sql, write=False):
    cmd = ["npx", "--yes", "wrangler@latest", "d1", "execute", DB,
           "--local" if args.local else "--remote", "--json", "--command", sql]
    if args.persist_to:
        cmd += ["--persist-to", args.persist_to]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if p.returncode != 0:
        die(f"wrangler d1 failed:\n{p.stdout[-800:]}\n{p.stderr[-800:]}")
    try:
        data = json.loads(p.stdout[p.stdout.index("["):])
    except ValueError:
        die(f"could not read wrangler output:\n{p.stdout[-800:]}")
    return data[0].get("results", [])


def render(tpl, vars, is_html):
    def sub(m):
        v = str(vars.get(m.group(1), ""))
        return html.escape(v, quote=True) if is_html else v
    return re.sub(r"\{\{(\w+)\}\}", sub, tpl)


def load_essay(slug, index_path):
    p = Path(index_path)
    if not p.exists():
        die(f"{p} does not exist. Build the site first (the build writes writing/index.json).")
    try:
        items = json.loads(p.read_text(encoding="utf-8") or "[]")
    except ValueError as e:
        die(f"{p} is not valid JSON: {e}")
    if not items:
        die(f"{p} has no essays yet.")
    for it in items:
        if it.get("slug") == slug:
            return it
    die(f"no essay with slug '{slug}'. Known slugs: " + ", ".join(i.get("slug", "?") for i in items))


def build(essay, unsub_url):
    v = {
        # One line each: a stray line break must never reach the Subject.
        "title": " ".join(str(essay.get("title", "")).split()),
        "subtitle": " ".join(str(essay.get("subtitle", "")).split()),
        "excerpt": essay.get("excerpt", ""),
        "url": essay.get("url", ""),
        "site_url": SITE,
        "unsubscribe_url": unsub_url,
    }
    if not v["title"] or not v["url"].startswith("https://"):
        die("essay needs a title and an https url in index.json.")
    txt = render((EMAILS / "essay.txt").read_text(encoding="utf-8"), v, False)
    htm = render((EMAILS / "essay.html").read_text(encoding="utf-8"), v, True)
    return v["title"], txt, htm


def unsub_link(token):
    return f"{SITE}/api/unsubscribe?t={token}"


def message(essay, to, token, sender, subject_prefix=""):
    subject, txt, htm = build(essay, unsub_link(token))
    return {
        "from": sender,
        "to": [to],
        "reply_to": REPLY_TO,
        "subject": subject_prefix + subject,
        "text": txt,
        "html": htm,
        "headers": {
            "List-Unsubscribe": f"<{unsub_link(token)}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    }


def resend(path, payload, key, idem=None):
    """Returns (ok, status, body_text). A network failure returns (False, None, message)."""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "User-Agent": "josiahkoplick-send/1"}
    if idem:
        headers["Idempotency-Key"] = idem
    req = urllib.request.Request(API + path, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return True, r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return False, e.code, e.read().decode(errors="replace")
    except Exception as e:  # timeout or connection trouble: outcome unknown
        return False, None, str(e)


def main():
    ap = argparse.ArgumentParser(description="Email one essay to the confirmed list.")
    ap.add_argument("slug")
    ap.add_argument("--to", metavar="ADDRESS", help="send a single test email to this address")
    ap.add_argument("--send", action="store_true", help="really send to all confirmed subscribers")
    ap.add_argument("--local", action="store_true", help="use the local D1 database (testing)")
    ap.add_argument("--persist-to", help="local D1 state directory (testing)")
    ap.add_argument("--index", default=str(ROOT / "writing" / "index.json"))
    args = ap.parse_args()
    if args.to and args.send:
        die("use either --to or --send, not both.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.slug):
        die("slug looks wrong.")

    essay = load_essay(args.slug, args.index)
    sender = os.environ.get("MAIL_FROM", DEFAULT_FROM)
    key = os.environ.get("RESEND_API_KEY", "")
    where = "local" if args.local else "remote"

    # Preview file (always).
    subject, txt, htm = build(essay, unsub_link("PREVIEW-TOKEN"))
    pdir = Path(tempfile.mkdtemp(prefix="essay-preview-"))
    (pdir / "preview.html").write_text(htm, encoding="utf-8")
    (pdir / "preview.txt").write_text(txt, encoding="utf-8")

    if args.to:
        if not key:
            die("RESEND_API_KEY is not set. Export it first.")
        msg = message(essay, args.to, "TEST-TOKEN-NOT-A-SUBSCRIBER", sender, "[TEST] ")
        ok, status, body = resend("/emails", msg, key)
        if not ok:
            die(f"Resend said {status}: {body[:400]}")
        print(f"Test email sent to {args.to}: {msg['subject']}")
        print("(The unsubscribe link in a test email is not a real subscriber's link.)")
        return

    sends = d1(args, f"SELECT slug, sent_at, recipient_count FROM sends WHERE slug = {sql_str(args.slug)}")
    subs = d1(args, "SELECT email, unsub_token FROM subscribers WHERE status = 'confirmed' ORDER BY id")

    print(f"Essay:      {essay['title']}")
    print(f"Subject:    {subject}")
    print(f"From:       {sender}")
    print(f"URL:        {essay['url']}")
    print(f"Database:   {where}")
    print(f"Recipients: {len(subs)} confirmed")
    print(f"Preview:    {pdir / 'preview.html'}")
    if sends:
        s = sends[0]
        print(f"\nALREADY SENT: this essay went out at unix time {s['sent_at']} to {s['recipient_count']} people.")

    if not args.send:
        print("\nDry run. Nothing sent. Add --to ADDRESS for a test email, or --send to mail the list.")
        return

    if sends:
        die("this essay is already in the sends table. It will not be sent twice.")
    if not key:
        die("RESEND_API_KEY is not set. Export it first.")
    if not subs:
        die("no confirmed subscribers.")

    typed = input(f"\nType the slug '{args.slug}' to send to {len(subs)} people now: ").strip()
    if typed != args.slug:
        die("slug did not match. Nothing sent.")

    # Reserve the slug first: if anything goes wrong mid-way, a re-run cannot double-send.
    now = int(time.time())
    d1(args, f"INSERT INTO sends (slug, subject, sent_at, recipient_count) VALUES "
             f"({sql_str(args.slug)}, {sql_str(subject)}, {now}, 0)")

    sent = 0
    for n in range(0, len(subs), BATCH):
        chunk = subs[n:n + BATCH]
        payload = [message(essay, s["email"], s["unsub_token"], sender) for s in chunk]
        ok, status, body = resend("/emails/batch", payload, key, idem=f"essay-{args.slug}-{now}-{n // BATCH}")
        if not ok:
            left = [s["email"] for s in subs[n:]]
            lf = pdir / "not-sent.txt"
            lf.write_text("\n".join(left) + "\n")
            d1(args, f"UPDATE sends SET recipient_count = {sent} WHERE slug = {sql_str(args.slug)}")
            die(f"batch {n // BATCH + 1} failed (HTTP {status}): {body[:400]}\n"
                f"{sent} people were sent before this. The slug stays locked in the sends table so nothing can go out twice.\n"
                f"Unsent addresses (batch {n // BATCH + 1} may be partly sent if the status above is empty): {lf}\n"
                f"Check the Resend dashboard before doing anything else.")
        sent += len(chunk)
        print(f"  batch {n // BATCH + 1}: {len(chunk)} accepted")

    d1(args, f"UPDATE sends SET recipient_count = {sent} WHERE slug = {sql_str(args.slug)}")
    print(f"\nSent '{subject}' to {sent} people and recorded it in sends.")


if __name__ == "__main__":
    main()
