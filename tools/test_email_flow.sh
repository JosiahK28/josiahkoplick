#!/usr/bin/env bash
# Local end-to-end test of the email list. Starts `wrangler dev --local` on port 8787 with a throwaway
# database, sends no real mail (no RESEND_API_KEY: confirm emails are printed to the log).
# Usage: bash tools/test_email_flow.sh
set -u
cd "$(dirname "$0")/.."
PORT=8787
BASE="http://localhost:$PORT"
WORK="$(mktemp -d)"
LOG="$WORK/dev.log"
PERSIST="$WORK/state"
W="npx --yes wrangler@latest"
pass=0; fail=0
ok()   { echo "PASS  $1"; pass=$((pass+1)); }
bad()  { echo "FAIL  $1  ($2)"; fail=$((fail+1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "got '$2', want '$3'"; fi; }
q() { $W d1 execute josiahkoplick-letters --local --persist-to "$PERSIST" --json --command "$1" 2>/dev/null; }
val() { q "$1" | python3 -c 'import sys,json; r=json.load(sys.stdin)[0]["results"]; print(list(r[0].values())[0] if r else "")'; }
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
loc()  { curl -s -o /dev/null -w '%{redirect_url}' "$@"; }
# Signup work (lookup, write, mail) runs after the reply (ctx.waitUntil), so let it land before counting.
mails() { sleep 0.6; grep -c '^\[dev mail\]' "$LOG"; }

$W d1 migrations apply josiahkoplick-letters --local --persist-to "$PERSIST" >/dev/null 2>&1 || { echo "migrations failed"; exit 1; }
$W dev --local --infer-origin-from-routes=false --port $PORT --persist-to "$PERSIST" --var SITE_URL:$BASE --var IP_SALT:test-salt >"$LOG" 2>&1 &
PID=$!
trap 'kill $PID 2>/dev/null; pkill -P $PID 2>/dev/null; rm -rf "$WORK"' EXIT
for i in $(seq 1 60); do curl -s -o /dev/null "$BASE/" && break; sleep 1; done

# --- subscribe ---
check "subscribe -> 303 check" "$(loc -X POST -d 'email=Reader1@Example.com&source=/writing/x/' $BASE/api/subscribe)" "$BASE/subscribe/?status=check"
check "subscribe returns 303" "$(code -X POST -d 'email=reader1@example.com' $BASE/api/subscribe)" "303"
check "row is pending, lowercased" "$(val "select status from subscribers where email='reader1@example.com'")" "pending"
check "consent text stored" "$(val "select count(*) from subscribers where consent_text like 'One email from Josiah Koplick%'")" "1"
check "source stored" "$(val "select source from subscribers where email='reader1@example.com'")" "/writing/x/"
check "duplicate pending within cooldown sends no second mail" "$(mails)" "1"
LINK="$(grep -o "http[^ ]*/api/confirm?token=[A-Za-z0-9_-]*" "$LOG" | tail -1)"
[ -n "$LINK" ] && ok "confirm link printed in dev log" || bad "confirm link printed in dev log" "none found"
check "token stored hashed (not in DB)" "$(val "select count(*) from subscribers where confirm_token_hash like '%${LINK##*=}%'")" "0"

# --- confirm ---
check "confirm -> confirmed" "$(loc "$LINK")" "$BASE/subscribe/?status=confirmed"
check "row is confirmed" "$(val "select status from subscribers where email='reader1@example.com'")" "confirmed"
check "confirmed_at recorded" "$(val "select confirmed_at is not null from subscribers where email='reader1@example.com'")" "1"

# --- duplicate on confirmed ---
BEFORE="$(mails)"
check "duplicate confirmed subscribe -> 303 check" "$(loc -X POST -d 'email=reader1@example.com' $BASE/api/subscribe)" "$BASE/subscribe/?status=check"
check "duplicate confirmed sends nothing" "$(mails)" "$BEFORE"

# --- honeypot ---
check "honeypot -> 303 check" "$(loc -X POST -d 'email=bot@example.com&website=http://spam.example.org' $BASE/api/subscribe)" "$BASE/subscribe/?status=check"
check "honeypot stores nothing" "$(val "select count(*) from subscribers where email='bot@example.com'")" "0"
check "honeypot sends nothing" "$(mails)" "$BEFORE"

# --- bad email ---
check "bad email -> invalid" "$(loc -X POST -d 'email=not-an-email' $BASE/api/subscribe)" "$BASE/subscribe/?status=invalid"
check "empty body -> invalid" "$(loc -X POST -d '' $BASE/api/subscribe)" "$BASE/subscribe/?status=invalid"
check "header-injection email -> invalid" "$(loc -X POST --data-urlencode $'email=a@example.com\nbcc:x@example.org' $BASE/api/subscribe)" "$BASE/subscribe/?status=invalid"
check "bad email stores nothing" "$(val "select count(*) from subscribers")" "1"

# --- JSON ---
J="$(curl -s -X POST -H 'accept: application/json' -H 'content-type: application/json' -d '{"email":"reader2@example.com","source":"/"}' $BASE/api/subscribe)"
check "JSON subscribe" "$J" '{"ok":true,"status":"check"}'
check "JSON bad email -> 400" "$(code -X POST -H 'accept: application/json' -d 'email=zzz' $BASE/api/subscribe)" "400"

# --- confirm: garbage and expired ---
check "garbage token -> invalid" "$(loc "$BASE/api/confirm?token=garbage")" "$BASE/subscribe/?status=invalid"
check "unknown valid-shape token -> invalid" "$(loc "$BASE/api/confirm?token=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")" "$BASE/subscribe/?status=invalid"
check "no token -> invalid" "$(loc "$BASE/api/confirm")" "$BASE/subscribe/?status=invalid"
LINK2="$(grep -o "http[^ ]*/api/confirm?token=[A-Za-z0-9_-]*" "$LOG" | tail -1)"
q "update subscribers set confirm_expires_at = 1 where email='reader2@example.com'" >/dev/null
check "expired token -> invalid" "$(loc "$LINK2")" "$BASE/subscribe/?status=invalid"
check "expired token leaves row pending" "$(val "select status from subscribers where email='reader2@example.com'")" "pending"

# --- resubscribe after pending expiry gets a new mail ---
q "update subscribers set confirm_sent_at = 1 where email='reader2@example.com'" >/dev/null
B2="$(mails)"
curl -s -o /dev/null -X POST -d 'email=reader2@example.com' $BASE/api/subscribe
check "re-subscribe of expired pending sends a new mail" "$(mails)" "$((B2+1))"

# --- unsubscribe ---
UT="$(val "select unsub_token from subscribers where email='reader1@example.com'")"
check "GET unsubscribe -> leave page" "$(loc "$BASE/api/unsubscribe?t=$UT")" "$BASE/subscribe/?status=leave&t=$UT"
LEAVE_HTML="$(curl -s "$BASE/subscribe/?status=leave&t=$UT")"
check "no-JS leave form is shown" "$(printf '%s' "$LEAVE_HTML" | grep -c '<form class="signup unsub" action="/api/unsubscribe" method="post" data-leave>')" "1"
check "no-JS leave form carries the token" "$(printf '%s' "$LEAVE_HTML" | grep -c "name=\"t\" value=\"$UT\"")" "1"
check "leave page with junk token keeps form hidden" "$(curl -s "$BASE/subscribe/?status=leave&t=%3Cscript%3E" | grep -c 'data-leave hidden')" "1"
check "GET unsubscribe does NOT unsubscribe" "$(val "select status from subscribers where email='reader1@example.com'")" "confirmed"
check "POST unsubscribe -> left" "$(loc -X POST -d "t=$UT" $BASE/api/unsubscribe)" "$BASE/subscribe/?status=left"
check "POST unsubscribe unsubscribes" "$(val "select status from subscribers where email='reader1@example.com'")" "unsubscribed"
check "unsubscribed_at recorded" "$(val "select unsubscribed_at is not null from subscribers where email='reader1@example.com'")" "1"
check "bad unsub token -> invalid" "$(loc -X POST -d 't=nope' $BASE/api/unsubscribe)" "$BASE/subscribe/?status=invalid"

# --- one-click (RFC 8058) ---
q "update subscribers set status='confirmed', unsubscribed_at=NULL where email='reader1@example.com'" >/dev/null
check "one-click POST -> 200" "$(code -X POST -d 'List-Unsubscribe=One-Click' "$BASE/api/unsubscribe?t=$UT")" "200"
check "one-click unsubscribes" "$(val "select status from subscribers where email='reader1@example.com'")" "unsubscribed"

# --- resubscribe after unsubscribing ---
B3="$(mails)"
curl -s -o /dev/null -X POST -d 'email=reader1@example.com' $BASE/api/subscribe
check "unsubscribed address can sign up again (pending, mail sent)" "$(val "select status from subscribers where email='reader1@example.com'")|$(( $(mails) - B3 ))" "pending|1"
check "unsub token stable across resubscribe" "$(val "select unsub_token from subscribers where email='reader1@example.com'")" "$UT"

# --- a repeat signup resends the same link, so the older email still works (added 2026-12-13) ---
curl -s -o /dev/null -X POST -d 'email=reader9@example.com' $BASE/api/subscribe; sleep 0.6
L9A="$(grep -o "http[^ ]*/api/confirm?token=[A-Za-z0-9_-]*" "$LOG" | tail -1)"
q "update subscribers set confirm_sent_at = 1 where email='reader9@example.com'" >/dev/null   # skip the cooldown
curl -s -o /dev/null -X POST -d 'email=reader9@example.com' $BASE/api/subscribe; sleep 0.6
L9B="$(grep -o "http[^ ]*/api/confirm?token=[A-Za-z0-9_-]*" "$LOG" | tail -1)"
check "repeat signup sends the same link" "$([ -n "$L9A" ] && [ "$L9A" = "$L9B" ] && echo same || echo different)" "same"
check "first email's link confirms after a repeat signup" "$(loc "$L9A")" "$BASE/subscribe/?status=confirmed"
check "repeat-signup row confirmed" "$(val "select status from subscribers where email='reader9@example.com'")" "confirmed"

# --- confirm survives mail scanners (added 2026-12-07 review) ---
IP3="-H cf-connecting-ip:198.51.100.7"
curl -s -o /dev/null -X POST $IP3 -d 'email=reader3@example.com' $BASE/api/subscribe
LINK3="$(grep -o "http[^ ]*/api/confirm?token=[A-Za-z0-9_-]*" "$LOG" | tail -1)"
curl -s -o /dev/null -I "$LINK3"
check "HEAD on confirm link changes nothing" "$(val "select status from subscribers where email='reader3@example.com'")" "pending"
check "scanner GET confirms" "$(loc "$LINK3")" "$BASE/subscribe/?status=confirmed"
check "reader's own later click still says confirmed" "$(loc "$LINK3")" "$BASE/subscribe/?status=confirmed"
check "old confirm link after unsubscribing -> invalid" "$(loc "$LINK")" "$BASE/subscribe/?status=invalid"

# --- cross-site signups refused ---
B4="$(mails)"
check "cross-site form POST -> error" "$(loc -X POST $IP3 -H 'sec-fetch-site: cross-site' -d 'email=victim@example.com' $BASE/api/subscribe)" "$BASE/subscribe/?status=error"
check "cross-site stores and sends nothing" "$(val "select count(*) from subscribers where email='victim@example.com'")|$(( $(mails) - B4 ))" "0|0"
check "same-origin form POST works" "$(loc -X POST $IP3 -H 'sec-fetch-site: same-origin' -d 'email=reader4@example.com&source=//evil.example/x' $BASE/api/subscribe)" "$BASE/subscribe/?status=check"
check "source starting // is dropped" "$(val "select source from subscribers where email='reader4@example.com'")" ""

# --- status pages work without JS ---
CHK="$(curl -s "$BASE/subscribe/?status=check")"
check "no-JS status=check message shown" "$(printf '%s' "$CHK" | grep -c 'data-status="check" role="status">')" "1"
check "no-JS status page drops the noscript note" "$(printf '%s' "$CHK" | grep -c '<noscript>')" "0"
check "no-JS status=confirmed hides the signup form" "$(curl -s "$BASE/subscribe/?status=confirmed" | grep -c 'data-signup hidden')" "1"
check "unknown status leaves the page as built" "$(curl -s "$BASE/subscribe/?status=zzz" | grep -c 'role="status" hidden')" "5"
check "leave page is never cached" "$(curl -s -D - -o /dev/null "$BASE/subscribe/?status=leave&t=$UT" | grep -ci '^cache-control: private, no-store')" "1"

# --- routing ---
check "/api/essays gone -> 404" "$(code $BASE/api/essays)" "404"
check "/api/essays body is JSON" "$(curl -s $BASE/api/essays | head -c 22)" '{"error":"not_found"}'
check "unknown /api -> 404" "$(code $BASE/api/nope)" "404"
check "GET /api/subscribe -> 405" "$(code $BASE/api/subscribe)" "405"
check "POST /api/confirm -> 405" "$(code -X POST $BASE/api/confirm)" "405"

# --- rate limit ---
for i in $(seq 1 22); do R="$(code -X POST -H 'cf-connecting-ip: 203.0.113.9' -d "email=rate$i@example.com" $BASE/api/subscribe)"; done
check "rate limit kicks in (last of 22 -> 303 to error)" "$(loc -X POST -H 'cf-connecting-ip: 203.0.113.9' -d 'email=rate99@example.com' $BASE/api/subscribe)" "$BASE/subscribe/?status=error"
check "over the limit writes nothing more" "$(val "select max(count) from rate_limits where key not like 'addr:%' and key != 'global'")" "20"
check "no raw IP stored" "$(val "select count(*) from rate_limits where key like '%203.0.113.9%'")" "0"

# --- IPv6: one /64 shares a bucket ---
for i in $(seq 1 20); do curl -s -o /dev/null -X POST -H "cf-connecting-ip: 2001:db8:aa:bb::$i" -d "email=v6n$i@example.com" $BASE/api/subscribe; done
check "IPv6 addresses in one /64 share a limit" "$(loc -X POST -H 'cf-connecting-ip: 2001:db8:aa:bb:ffff::1' -d 'email=v6x@example.com' $BASE/api/subscribe)" "$BASE/subscribe/?status=error"
check "another /64 is not limited" "$(loc -X POST -H 'cf-connecting-ip: 2001:db8:aa:bc::1' -d 'email=v6y@example.com' $BASE/api/subscribe)" "$BASE/subscribe/?status=check"

# --- one inbox gets at most 3 confirmation mails a day, however it is spelled ---
B5="$(mails)"
for v in bomb.target bombtarget+a b.o.m.b.target+b Bomb.Target+c bo.mbtarget+d; do
  q "update subscribers set confirm_sent_at = 1" >/dev/null   # skip the 60 s cooldown
  curl -s -o /dev/null -X POST -H "cf-connecting-ip: 198.51.100.$RANDOM" --data-urlencode "email=$v@gmail.com" $BASE/api/subscribe
done
check "Gmail dots and +tags capped at 3 mails a day" "$(( $(mails) - B5 ))" "3"
check "capped signup still looks the same to the caller" "$(loc -X POST -H 'cf-connecting-ip: 198.51.100.250' --data-urlencode 'email=bombtarget+z@gmail.com' $BASE/api/subscribe)" "$BASE/subscribe/?status=check"

# --- site basics ---
H="$(curl -s -D - -o /dev/null $BASE/)"
echo "$H" | grep -qi "form-action 'self'" && ok "CSP has form-action 'self'" || bad "CSP form-action" "$H"
echo "$H" | grep -qi "form-action 'none'" && bad "CSP no longer 'none'" "still none" || ok "CSP no longer form-action 'none'"
for h in strict-transport-security x-content-type-options referrer-policy permissions-policy cross-origin-opener-policy; do
  echo "$H" | grep -qi "^$h:" && ok "header $h on /" || bad "header $h on /" "missing"
done
check "www -> 308 to bare domain" "$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' -H 'Host: www.localhost:8787' $BASE/ )" "308 http://localhost:8787/"
echo "$(curl -s -D - -o /dev/null -H 'Host: www.localhost:8787' $BASE/)" | grep -qi "^content-security-policy" && ok "security headers on www redirect" || bad "security headers on www redirect" "missing"

echo; echo "passed: $pass  failed: $fail"
[ "$fail" -eq 0 ]
