#!/usr/bin/env bash
# Security checks against the running web console: server-side permissions, the proxy,
# tenant isolation, session renewal and ending, and security headers.
#
#   ./scripts/security_checks.sh                 # demo org "Meridian Biologics 2"
#   DOMAIN=meridian.example.com ./scripts/security_checks.sh
#
# Needs: backend (./start.sh) and frontend (npm run preview) running, curl, python3.
# Side effects: creates one throw-away user "x6-<time>@<domain>" and deactivates it.
# It signs in 8 times; sign-in is rate-limited to 10 a minute, so it may pause up to a minute.
set -uo pipefail

WEB="${WEB:-http://localhost:3001}"
DOMAIN="${DOMAIN:-meridian2.example.com}"
OTHER_DOMAIN="${OTHER_DOMAIN:-meridian.example.com}"
PASSWORD="${PASSWORD:-PharmaDemo2026!}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

pass=0
fail=0
ok() { echo "  PASS  $1"; pass=$((pass + 1)); }
bad() { echo "  FAIL  $1"; fail=$((fail + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1 ($2)"; else bad "$1: expected $3, got $2"; fi; }

# login <email> <jar> [password]  -> HTTP status; the session lands in the cookie jar.
# Sign-in is limited to 10 a minute per address (your own browser sign-ins count too), so a 429
# is waited out (Retry-After) and tried once more instead of being reported as a failure.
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
# status <jar> <path> [method] [json]  -> HTTP status of a proxied API call (jar is updated)
status() {
  curl -s -o "$TMP/body" -w '%{http_code}' -b "$2" -c "$2" -X "${3:-GET}" \
    ${4:+-H 'Content-Type: application/json' -d "$4"} "$WEB$1"
}
json() { python3 -c "import json,sys; d=json.load(open('$TMP/body')); print($1)"; }

echo "PharmaTrace security checks against $WEB (org: $DOMAIN)"
first="$(login "owner@$DOMAIN" "$TMP/owner")"
if [ "$first" != 200 ]; then
  echo "Cannot sign in as owner@$DOMAIN (HTTP $first)."
  [ "$first" = 429 ] && echo "Too many sign-ins in the last minute: wait 60 seconds and run again."
  exit 2
fi

echo "== The server enforces permissions"
login "auditor@$DOMAIN" "$TMP/auditor" >/dev/null
check "Viewer reading the user list" "$(status /api/backend/api/v1/users "$TMP/auditor")" 403
login "warehouse@$DOMAIN" "$TMP/warehouse" >/dev/null
check "Warehouse staff reading the user list" "$(status /api/backend/api/v1/users "$TMP/warehouse")" 403
check "Warehouse staff creating a user" \
  "$(status /api/backend/api/v1/users "$TMP/warehouse" POST '{"email":"nope@example.com","first_name":"N","last_name":"O","role_name":"ADMIN"}')" 403

echo "== The proxy only forwards /api/v1"
check "Signed-in request for /metrics through the proxy" "$(status /api/backend/metrics "$TMP/owner")" 404
check "Signed-in request for /docs through the proxy" "$(status /api/backend/docs "$TMP/owner")" 404

echo "== Organizations are isolated"
status "/api/backend/api/v1/batches?limit=1" "$TMP/owner" >/dev/null
BATCH="$(json "d['items'][0]['id']" 2>/dev/null)"
if [ "$(login "owner@$OTHER_DOMAIN" "$TMP/other")" = 200 ] && [ -n "$BATCH" ]; then
  check "Owner of $OTHER_DOMAIN opening a batch of $DOMAIN" \
    "$(status "/api/backend/api/v1/batches/$BATCH" "$TMP/other")" 404
else
  bad "could not sign in as owner@$OTHER_DOMAIN or read a batch (set OTHER_DOMAIN)"
fi

echo "== Session renewal when the 15-minute access token has expired"
# Simulate the expiry: drop the access cookie, keep the refresh cookie.
grep -v pt_access "$TMP/owner" >"$TMP/owner-expired"
check "Request with only the refresh cookie" "$(status /api/backend/api/v1/auth/me "$TMP/owner-expired")" 200
if grep -q pt_access "$TMP/owner-expired"; then ok "a new access cookie was issued"; else bad "no new access cookie issued"; fi

echo "== Ending sessions: sign out everywhere, and deactivation"
X6="x6-$(date +%s)@$DOMAIN"
X6PW="X6-Temp-Pass-$(date +%s)!"
CREATED="$(status /api/backend/api/v1/users "$TMP/owner" POST \
  "{\"email\":\"$X6\",\"password\":\"$X6PW\",\"first_name\":\"Security\",\"last_name\":\"Check\",\"role_name\":\"VIEWER\"}")"
X6ID="$(json "d['id']" 2>/dev/null)"
if [ "$CREATED" != 201 ] || [ -z "$X6ID" ]; then
  bad "could not create the throw-away user (HTTP $CREATED)"
else
  login "$X6" "$TMP/x6-a" "$X6PW" >/dev/null
  login "$X6" "$TMP/x6-b" "$X6PW" >/dev/null
  check "Second browser works before sign-out" "$(status /api/backend/api/v1/auth/me "$TMP/x6-b")" 200
  check "Sign out everywhere (first browser)" "$(status /api/backend/api/v1/auth/logout-all "$TMP/x6-a" POST)" 204
  grep -v pt_access "$TMP/x6-b" >"$TMP/x6-b-expired"
  check "Second browser once its access token expires" "$(status /api/backend/api/v1/auth/me "$TMP/x6-b-expired")" 401
  if grep -q pt_refresh "$TMP/x6-b-expired"; then bad "ended session's cookies were not cleared"; else ok "ended session's cookies were cleared"; fi

  login "$X6" "$TMP/x6-c" "$X6PW" >/dev/null
  check "Deactivate the user (as owner)" \
    "$(status "/api/backend/api/v1/users/$X6ID/status" "$TMP/owner" PATCH '{"is_active":false,"reason":"Security check"}')" 200
  check "Their open session after deactivation" "$(status /api/backend/api/v1/auth/me "$TMP/x6-c")" 401
  if grep -q pt_refresh "$TMP/x6-c"; then bad "deactivated user's cookies were not cleared"; else ok "deactivated user's cookies were cleared (no sign-in loop)"; fi
  code="$(login "$X6" "$TMP/x6-d" "$X6PW")"
  case "$code" in 401 | 403) ok "Signing in again after deactivation is refused ($code)" ;; *) bad "Signing in again after deactivation: expected 401/403, got $code" ;; esac
fi

echo "== Security headers on pages"
curl -s -D "$TMP/headers" -o /dev/null "$WEB/login"
if grep -qi '^x-frame-options: *DENY' "$TMP/headers"; then ok "X-Frame-Options: DENY"; else bad "X-Frame-Options: DENY missing"; fi
if grep -qi '^x-content-type-options: *nosniff' "$TMP/headers"; then ok "X-Content-Type-Options: nosniff"; else bad "X-Content-Type-Options: nosniff missing"; fi

echo
echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
