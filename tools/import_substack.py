#!/usr/bin/env python3
"""Import a Substack subscriber export (CSV) into the list as already-confirmed. Stdlib only.

  python3 tools/import_substack.py export.csv                  dry run: counts only
  python3 tools/import_substack.py export.csv --apply --local  write to the local database
  python3 tools/import_substack.py export.csv --apply --remote write to the live database

Existing addresses are left alone (INSERT OR IGNORE). Rows marked unsubscribed or inactive are skipped.
"""
import argparse
import csv
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = "josiahkoplick-letters"
CONSENT = "Subscribed to Josiah Koplick's essays on Substack; moved to this list with that consent."
EMAIL_RE = re.compile(r"^[^@\s<>,;\"()\\]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+$")


def q(s):
    return "'" + str(s).replace("'", "''") + "'"


def skip_reason(row):
    """Substack exports vary; honour any status-like column we recognise."""
    low = {(k or "").strip().lower(): (v or "").strip().lower() for k, v in row.items()}
    for col in ("status", "subscription_status", "subscriber_status"):
        if col in low and low[col] and low[col] not in ("active", "subscribed", "confirmed", "paid", "free", "trial"):
            return f"{col}={low[col]}"
    for col in ("unsubscribed", "is_unsubscribed", "unsubscribed_at"):
        if low.get(col) and low[col] not in ("0", "false", "no"):
            return f"{col} set"
    for col in ("active_subscription", "active", "is_active", "is_subscribed"):
        if col in low and low[col] in ("false", "0", "no"):
            return f"{col}={low[col]}"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--apply", action="store_true")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--local", action="store_true")
    g.add_argument("--remote", action="store_true")
    ap.add_argument("--persist-to", help="local D1 state directory (testing)")
    args = ap.parse_args()
    if args.apply and not (args.local or args.remote):
        sys.exit("--apply needs --local or --remote.")

    seen, skipped, bad, dup = set(), {}, 0, 0
    with open(args.csv, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        cols = [(c or "").strip().lower() for c in (rd.fieldnames or [])]
        if "email" not in cols:
            sys.exit(f"no 'email' column. Columns found: {cols}")
        for row in rd:
            row = {(k or "").strip().lower(): v for k, v in row.items()}
            email = (row.get("email") or "").strip().lower()
            if not EMAIL_RE.match(email) or len(email) > 254:
                bad += 1
                continue
            why = skip_reason(row)
            if why:
                skipped[why] = skipped.get(why, 0) + 1
                continue
            if email in seen:
                dup += 1
                continue
            seen.add(email)

    print(f"File:           {args.csv}")
    print(f"To import:      {len(seen)}")
    print(f"Skipped (not subscribed): {sum(skipped.values())} {skipped or ''}")
    print(f"Invalid emails: {bad}")
    print(f"Duplicate rows: {dup}")
    if not args.apply:
        print("\nDry run. Nothing written. Add --apply --local (test) or --apply --remote (live).")
        return

    now = int(time.time())
    lines = []
    for email in sorted(seen):
        lines.append(
            "INSERT OR IGNORE INTO subscribers (email, status, unsub_token, source, created_at, confirmed_at, consent_text) VALUES "
            f"({q(email)}, 'confirmed', {q(secrets.token_urlsafe(32))}, 'substack-import', {now}, {now}, {q(CONSENT)});"
        )
    sqlfile = Path(tempfile.mkdtemp(prefix="substack-import-")) / "import.sql"
    sqlfile.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cmd = ["npx", "--yes", "wrangler@latest", "d1", "execute", DB, "--remote" if args.remote else "--local",
           "--file", str(sqlfile)]
    if args.persist_to:
        cmd += ["--persist-to", args.persist_to]
    print(f"\nWriting {len(lines)} rows ({'REMOTE' if args.remote else 'local'}) from {sqlfile}")
    sys.exit(subprocess.run(cmd, cwd=ROOT).returncode)


if __name__ == "__main__":
    main()
