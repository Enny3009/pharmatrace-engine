#!/usr/bin/env bash
# Password reset checks A.5.5-A.5.7 of docs/FRONTEND_TEST_GUIDE.md, run against the running web
# console and Mailpit: the emailed link sets a new password, works only once, and ends every
# session that was open before the reset.
#
#   ./scripts/password_reset_checks.sh
#   DOMAIN=meridian.example.com ./scripts/password_reset_checks.sh
#
# Needs: backend and worker (./start.sh), frontend (npm run preview), Mailpit, curl, python3.
# Side effects: creates one throw-away user "a5-<time>@<domain>" and deactivates it afterwards.
set -uo pipefail

WEB="${WEB:-http://localhost:3001}"
MAILPIT="${MAILPIT:-http://localhost:8026}"
DOMAIN="${DOMAIN:-meridian2.example.com}"
PASSWORD="${PASSWORD:-PharmaDemo2026!}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

pass=0
fail=0
ok() { echo "  PASS  $1"; pass=$((pass + 1)); }
bad() { echo "  FAIL  $1"; fail=$((fail + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1 ($2)"; else bad "$1: expected $3, got $2"; fi; }

# login <email> <jar> [password] -> HTTP status. A 429 (10 sign-ins a minute) is waited out once.
login() {
  local code wait
  for attempt in 1 2; do
    code="$(curl -s -o /dev/null -D "$TMP/login-headers" -w '%{http_code}' -c "$2" \
      -H 'Content-Type: application/json' \
      -d "{\"email\":\"$1\",\"password\":\"${3:-$PASSWORD}\"}" "$WEB/api/auth/login")"
    [ "$code" != 429 ] || [ "$attempt" = 2 ] && break
    wait="$(grep -i '^retry-after:' "$TMP/login-headers" | tr -dc '0-9')"
    wait="${wait:-60}"
    echo "        (sign-in limit reached; waiting ${wait}s before trying again)" >&2
    sleep "$((wait + 1))"
  done
  echo "$code"
}
# status <jar> <path> [method] [json] -> HTTP status of a proxied API call (jar is updated)
status() {
  curl -s -o "$TMP/body" -w '%{http_code}' -b "$2" -c "$2" -X "${3:-GET}" \
    ${4:+-H 'Content-Type: application/json' -d "$4"} "$WEB$1"
}
json() { python3 -c "import json,sys; d=json.load(open('$TMP/body')); print($1)"; }

echo "PharmaTrace password reset checks against $WEB (org: $DOMAIN, mail: $MAILPIT)"
if ! curl -sf "$MAILPIT/api/v1/messages?limit=1" >/dev/null; then
  echo "Mailpit is not reachable at $MAILPIT (set MAILPIT)."
  exit 2
fi
first="$(login "owner@$DOMAIN" "$TMP/owner")"
if [ "$first" != 200 ]; then
  echo "Cannot sign in as owner@$DOMAIN (HTTP $first)."
  exit 2
fi

STAMP="$(date +%s)"
USER_EMAIL="a5-$STAMP@$DOMAIN"
OLD_PW="A5-Old-Pass-$STAMP!"
NEW_PW="A5-New-Pass-$STAMP!"
CREATED="$(status /api/backend/api/v1/users "$TMP/owner" POST \
  "{\"email\":\"$USER_EMAIL\",\"password\":\"$OLD_PW\",\"first_name\":\"Reset\",\"last_name\":\"Check\",\"role_name\":\"VIEWER\"}")"
USER_ID="$(json "d['id']" 2>/dev/null)"
if [ "$CREATED" != 201 ] || [ -z "$USER_ID" ]; then
  echo "Could not create the throw-away user (HTTP $CREATED)."
  exit 2
fi

echo "Setup  A second browser is signed in, then a reset link is requested and emailed"
check "Second browser signs in with the old password" "$(login "$USER_EMAIL" "$TMP/other" "$OLD_PW")" 200
check "Second browser works before the reset" "$(status /api/backend/api/v1/auth/me "$TMP/other")" 200
curl -s -o /dev/null -c "$TMP/anon" "$WEB/login"
check "Forgot password request" \
  "$(status /api/backend/api/v1/auth/forgot-password "$TMP/anon" POST "{\"email\":\"$USER_EMAIL\"}")" 202

# The worker sends the email; wait up to 60 seconds for it to reach Mailpit.
TOKEN=""
for _ in $(seq 1 30); do
  ID="$(curl -s -G "$MAILPIT/api/v1/search" --data-urlencode "query=to:\"$USER_EMAIL\"" |
    python3 -c 'import json,sys; m=json.load(sys.stdin).get("messages") or []; print(m[0]["ID"] if m else "")')"
  if [ -n "$ID" ]; then
    TOKEN="$(curl -s "$MAILPIT/api/v1/message/$ID" |
      python3 -c 'import json,re,sys; d=json.load(sys.stdin); m=re.search(r"token=([A-Za-z0-9_\-]+)", d.get("Text","")+d.get("HTML","")); print(m.group(1) if m else "")')"
    break
  fi
  sleep 2
done
if [ -z "$TOKEN" ]; then
  bad "no reset email with a link reached Mailpit within 60 seconds (is the worker running?)"
else
  ok "reset email arrived in Mailpit with a link"
  check "The link is usable before it is used" \
    "$(status /api/backend/api/v1/auth/reset-password/check "$TMP/anon" POST "{\"token\":\"$TOKEN\"}" && json "d['usable']")" "200True"

  echo "A.5.5  A valid new password is saved and works"
  check "Set the new password from the link" \
    "$(status /api/backend/api/v1/auth/reset-password "$TMP/anon" POST "{\"token\":\"$TOKEN\",\"new_password\":\"$NEW_PW\"}")" 204
  check "Sign in with the new password" "$(login "$USER_EMAIL" "$TMP/new" "$NEW_PW")" 200
  check "Sign in with the old password is refused" "$(login "$USER_EMAIL" "$TMP/old" "$OLD_PW")" 401

  echo "A.5.6  The same link does not work a second time"
  check "The link is no longer usable" \
    "$(status /api/backend/api/v1/auth/reset-password/check "$TMP/anon" POST "{\"token\":\"$TOKEN\"}" && json "d['usable']")" "200False"
  code="$(status /api/backend/api/v1/auth/reset-password "$TMP/anon" POST "{\"token\":\"$TOKEN\",\"new_password\":\"A5-Third-Pass-$STAMP!\"}")"
  case "$code" in 400 | 401 | 404 | 409 | 410) ok "Using the link again is refused ($code)" ;; *) bad "Using the link again: expected a refusal, got $code" ;; esac

  echo "A.5.7  Sessions opened before the reset are ended"
  # The 15-minute access cookie may still be valid; renewal must fail, so drop it as if it expired.
  grep -v pt_access "$TMP/other" >"$TMP/other-expired"
  check "Second browser's next request once its access token expires" \
    "$(status /api/backend/api/v1/auth/me "$TMP/other-expired")" 401
  if grep -q pt_refresh "$TMP/other-expired"; then bad "ended session's cookies were not cleared"; else ok "ended session's cookies were cleared (sent to sign in)"; fi
fi

status "/api/backend/api/v1/users/$USER_ID/status" "$TMP/owner" PATCH '{"is_active":false,"reason":"A.5 check finished"}' >/dev/null
echo "Cleanup  throw-away user $USER_EMAIL deactivated"

echo
echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
