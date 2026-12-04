# PharmaTrace – Manual Test Guide (Backend API)

This guide walks through **every feature built so far** in a realistic order, so each step
creates the data the next step needs. Follow it top to bottom the first time.

> Scope: the backend API (Parts 0–16). The web console has its own A–Z checklist in
> [FRONTEND_TEST_GUIDE.md](FRONTEND_TEST_GUIDE.md) (Part 17 points to it).

**How to read each step**

- **As** – which user to be logged in as (see Part 2 for creating them)
- **Call** – the endpoint (open it in Swagger and click *Try it out*)
- **Body** – what to paste
- **Expect** – what must happen. If something differs, note the step number and the response.

Write down every `id` you get back – later steps need them. A simple notes file with
`WAREHOUSE_ID=…`, `LOC_A=…` etc. works well.

---

## Part 0 – Start everything

```bash
cd ~/pharmatrace                                 # project root: backend/ and frontend/ live here
docker compose up -d --build                     # web, API, worker, beat, Postgres, Redis, RabbitMQ, MinIO, Mailpit
docker compose --profile observability up -d     # optional: Prometheus + Grafana
docker compose ps                                # every service "Up"/"healthy", migrate "Exited (0)"
```

| Tool | URL | Login |
|---|---|---|
| Web console | http://localhost:3001 | your users ([FRONTEND_TEST_GUIDE.md](FRONTEND_TEST_GUIDE.md)) |
| Swagger (API) | http://localhost:8000/api/v1/docs | Bearer token (see 1.3) |
| Mailpit (all emails) | http://localhost:8026 | – |
| RabbitMQ | http://localhost:15672 | `pharma_rabbit` / `pharma_rabbit_secure` |
| MinIO console | http://localhost:9001 | `minioadmin` / `minioadmin_secure` |
| Prometheus | http://localhost:9090 | – |
| Grafana | http://localhost:3002 | `admin` / `pharmatrace` |

### 0.1 Automated tests first (5 minutes, catches environment problems)

```bash
cd backend && .venv/bin/pytest -v && cd ..
```
**Expect:** `77 passed`. They use a separate `pharmatrace_test` database, so your data is untouched.

### 0.2 Things that will trip you up while testing

- **Access tokens expire after 15 minutes.** On `401`, log in again (or use `/auth/refresh`).
- **Login is rate-limited to 10 per minute per IP.** Logging in as many users quickly → `429`.
  Wait a minute, or for a long session put `RATE_LIMIT_AUTH=100/60` in `backend/.env` and run
  `docker compose up -d api`.
- **Swagger "Authorize":** paste only the token (no `Bearer ` prefix).
- To switch user: *Authorize → Logout*, then authorize with the other user's token.
- Every error has the same shape: `{"error": {"code", "message", "details", "request_id"}}`.
  The `code` is what to check.

---

## Part 1 – Health, tenant registration, authentication

### 1.1 Health
- `GET /api/v1/health/live` → `200 {"status": "alive"}`
- `GET /api/v1/health/ready` → `200`, `postgres`, `redis`, `broker` all `"ok"`
- Stop Redis (`docker compose stop redis`), call `/ready` again → **`503`**, `redis: "error…"`.
  Start it again (`docker compose start redis`).

### 1.2 Register your organization
**Call** `POST /auth/register`
```json
{
  "organization_name": "Acme Biologics",
  "legal_name": "Acme Biologics GmbH",
  "license_number": "EU-GMP-0001",
  "admin_email": "owner@acme.example.com",
  "admin_password": "Owner-Password-2026!",
  "admin_first_name": "Olivia",
  "admin_last_name": "Owner"
}
```
**Expect:** `201`, role `OWNER`, `permissions` lists all 46 permissions.
Same body again → `409 ORGANIZATION_EXISTS`. Password shorter than 12 chars → `422 VALIDATION_ERROR`.

### 1.3 Log in and authorize Swagger
`POST /auth/login` `{"email": "owner@acme.example.com", "password": "Owner-Password-2026!"}`
→ `200` with `access_token` and `refresh_token`. Click **Authorize**, paste the access token.
`GET /auth/me` → your profile with `permissions`.

### 1.4 Refresh-token rotation and theft detection
1. `POST /auth/refresh` with `{"refresh_token": "<token from 1.3>"}` → `200`, **new** refresh token.
2. Repeat step 1 with the **old** token → `401 REFRESH_TOKEN_REUSED`.
3. Try the **new** token from step 1 → also `401` (the whole session family was revoked).
4. Log in again to continue.

### 1.5 Logout
`POST /auth/logout` with a fresh refresh token → `204`; refreshing with it → `401`.

### 1.6 Profile
`PATCH /auth/me` `{"phone": "+4915112345678"}` → `200`, phone set.

### 1.7 Account lockout (21 CFR §11.300)
Do this with a test user later (Part 2), not the owner:
5× `POST /auth/login` with a wrong password → 5th returns **`403 ACCOUNT_LOCKED`**.
Correct password now also refused for 15 min.

### 1.8 Forgot / reset password (email)
1. `POST /auth/forgot-password` `{"email": "owner@acme.example.com"}` → `202`.
2. `POST /auth/forgot-password` with an unknown email → **identical** `202` message (no account enumeration).
3. Open **Mailpit** → "Reset your PharmaTrace password" email with a link containing `token=…`.
4. `POST /auth/reset-password` `{"token": "<from email>", "new_password": "Owner-Password-2027!"}` → `204`.
5. Same token again → `401 INVALID_RESET_TOKEN` (single use).
6. Old access token → `401` (all sessions revoked). Log in with the new password.

### 1.9 Change password
`POST /auth/change-password` `{"current_password": "…", "new_password": "…"}` → `204`;
the token you used is now rejected. Wrong current password → `401`.

---

## Part 2 – Users, roles, permissions

Create one user per role (as **Owner**), `POST /users`. Use password `Team-Password-2026!` for all:

| email | role_name | used for |
|---|---|---|
| procurement@acme.example.com | PROCUREMENT_OFFICER | suppliers, POs |
| warehouse@acme.example.com | WAREHOUSE_STAFF | receiving, issuing, sensors |
| qa@acme.example.com | QA_OFFICER | inspections, approvals, batch release |
| manager@acme.example.com | INVENTORY_MANAGER | adjustment/transfer approval, write-offs |
| compliance@acme.example.com | COMPLIANCE_OFFICER | incidents, rules, audit |

```json
{"email": "qa@acme.example.com", "password": "Team-Password-2026!", "first_name": "Quinn",
 "last_name": "QA", "phone": "+4915100000001", "role_name": "QA_OFFICER"}
```
**Expect:** `201` each. Same email again (in this or any other organization) → `409 EMAIL_TAKEN`.

### 2.1 Roles and the permission catalog
- `GET /permissions` → 46 permissions. `GET /roles` → 10 system roles with their permissions.
- `GET /meta/state-machines` → allowed status transitions for every workflow (no login needed).

### 2.2 Permissions are enforced (and change live)
1. As **warehouse**: `GET /audit-ledger` → `403 INSUFFICIENT_PERMISSIONS`, `details.missing: ["audit.read"]`.
2. As **Owner**: `PUT /roles/{WAREHOUSE_STAFF id}/permissions` removing `inventory.issue`.
3. As **warehouse** (same token, no re-login): try a stock issue later → `403`. Put the permission back.

### 2.3 Custom role + privilege-escalation guard
1. As Owner: `POST /roles` `{"name": "AUDITOR", "permissions": ["audit.read", "report.read"]}` → `201`.
2. `POST /roles` with name `ADMIN` → `409 ROLE_NAME_RESERVED`.
3. `DELETE /roles/{QA_OFFICER id}` → `403 SYSTEM_ROLE_PROTECTED`.
4. Create a role with `role.manage` + `role.read` only, give it to a user, log in as them and try
   `PUT /roles/{id}/permissions` adding `batch.release` → `403 PRIVILEGE_ESCALATION_BLOCKED`.

### 2.4 User administration
- `GET /users?search=qa` → filtered page. `GET /users/{id}`. `PATCH /users/{id}` `{"phone": "…"}`.
- `PATCH /users/{id}/role` on yourself → `403 SELF_ROLE_CHANGE_BLOCKED`.
- Deactivate a throwaway user: `PATCH /users/{id}/status` `{"is_active": false, "reason": "Left"}` →
  their existing token now gets `401/403`. `DELETE /users/{your own id}` → `403 SELF_DEACTIVATION_BLOCKED`.

---

## Part 3 – Master data

### 3.1 Warehouse and locations (as **Owner** or **manager**)
`POST /warehouses` `{"code": "WH-BER-01", "name": "Berlin Cold Hub", "city": "Berlin", "country": "DE"}`
→ save `WAREHOUSE_ID`.

`POST /warehouses/{WAREHOUSE_ID}/locations` twice:
```json
{"code": "COLD-A1", "name": "Cold room A / bin 1", "zone": "COLD", "shelf": "A", "bin": "1",
 "temperature_zone": "REFRIGERATED_2_8C", "capacity": 10000}
```
and `COLD-A2` (same body, different code) → save `LOC_A`, `LOC_B`.
- `GET /warehouses`, `GET /warehouses/{id}/locations`, `GET /locations/{LOC_A}`.
- Duplicate code → `409 LOCATION_CODE_TAKEN`.

### 3.2 Product category and product
`POST /product-categories` `{"name": "Vaccines"}` → `CATEGORY_ID`. Again with `"vaccines"` → `409 CATEGORY_EXISTS`.

`POST /products`
```json
{"sku": "VAX-FLU-01", "name": "Influenza Vaccine 0.5 mL", "generic_name": "Influenza vaccine",
 "dosage_form": "PREFILLED_SYRINGE", "strength": "0.5 mL", "unit_of_measure": "SYRINGE",
 "storage_type": "REFRIGERATED_2_8C", "min_temperature": 2, "max_temperature": 8,
 "reorder_level": 50, "maximum_stock_level": 5000, "category_id": "<CATEGORY_ID>"}
```
→ `PRODUCT_ID`. `PATCH /products/{id}` `{"min_temperature": 9}` → `422 INVALID_TEMPERATURE_RANGE`.
`GET /products?search=flu`.

### 3.3 Supplier qualification (as **procurement**, then **qa**)
1. procurement: `POST /suppliers` `{"supplier_code": "sup-lonza", "name": "Lonza AG", "country": "CH", "email": "qa@lonza.example.com"}`
   → `SUPPLIER_ID`, `compliance_status: PENDING`.
2. procurement: try a PO now (step 4.1) → `422 UNAPPROVED_SUPPLIER`.
3. qa: `POST /suppliers/{id}/approve` `{}` → `APPROVED`.

---

## Part 4 – Procurement

### 4.1 Draft PO (as **procurement**)
`POST /purchase-orders`
```json
{"supplier_id": "<SUPPLIER_ID>", "po_number": "PO-2026-001", "currency": "EUR", "tax": "19.00",
 "items": [{"product_id": "<PRODUCT_ID>", "ordered_quantity": 200, "unit_cost": 12.50}]}
```
**Expect:** `subtotal 2500.00`, `total 2519.00`, status `DRAFT` → `PO_ID`.
- `POST /purchase-orders/{PO_ID}/items` with another product (create a 2nd product first, optional) → totals recalculate.
- `PATCH /purchase-orders/{PO_ID}` `{"notes": "Urgent"}` → ok while DRAFT.

### 4.2 Submit and Separation of Duties
1. procurement: `POST /purchase-orders/{PO_ID}/submit` → `PENDING_APPROVAL`.
2. procurement: `PATCH` the PO again → `409 PO_NOT_EDITABLE`.
3. As **Owner** (who did not create it) you *could* approve; as the **creator** it must fail:
   procurement has no approve permission → `403`. (If the owner creates a PO and tries to approve it → `403 CANNOT_APPROVE_OWN_WORK`.)
4. qa: `GET /approvals/pending` → the PO request is listed.
5. qa: `POST /approvals/{approval id}/approve` `{"comments": "Pricing checked"}` → `APPROVED`, and
   `GET /purchase-orders/{PO_ID}` → `APPROVED`.
6. Approving again → `409 INVALID_STATE_TRANSITION` with `allowed_targets`.
7. Mailpit: the QA user got an "Approval needed" email; procurement got "PO approved".

Also try: a 2nd PO → `submit` → qa `POST /purchase-orders/{id}/reject` `{"comments": "Wrong price"}`;
another → procurement `POST /purchase-orders/{id}/cancel` `{"reason": "Budget freeze"}`.

---

## Part 5 – Receiving, inspection, batch release (cGMP core)

### 5.1 Goods receipt (as **warehouse**)
`POST /purchase-orders/{PO_ID}/receipts`
```json
{"warehouse_id": "<WAREHOUSE_ID>", "receipt_number": "GR-2026-001",
 "items": [{"product_id": "<PRODUCT_ID>", "storage_location_id": "<LOC_A>", "quantity_received": 120}]}
```
→ `RECEIPT_ID`, `ITEM_ID` (inside `items`). Receiving **250** instead → `422 OVER_DELIVERY`.

### 5.2 Inspection (receiver cannot inspect)
1. warehouse: `POST /goods-receipts/{RECEIPT_ID}/inspect` → `403` (and would be SoD-blocked anyway).
2. qa: `POST /goods-receipts/{RECEIPT_ID}/accept` (before inspecting) → `409 INSPECTION_REQUIRED`.
3. qa: `POST /goods-receipts/{RECEIPT_ID}/inspect` `{"result": "CONDITIONAL", "notes": "2 cartons crushed"}` → `201`.
4. qa: partial acceptance:
```json
POST /goods-receipts/{RECEIPT_ID}/accept
{"batch_number": "FLU-24-001", "lot_number": "LOT-77", "manufacturing_date": "2026-10-01",
 "expiry_date": "2027-06-30", "accepted_quantities": [{"item_id": "<ITEM_ID>", "quantity": 115}]}
```
**Expect:** status `PARTIALLY_ACCEPTED`, accepted 115 / rejected 5; PO → `PARTIALLY_RECEIVED`.
5. Second delivery of the **same lot** via the guideline-2 alias `POST /receipts` (PO id in body), 80 units,
   inspect with `{"result": "PASSED", "batch_number": "FLU-24-001", "lot_number": "LOT-77", "manufacturing_date": "2026-10-01", "expiry_date": "2027-06-30"}`
   → one batch now holds 195; PO → `RECEIVED`.
6. Inspections router: `GET /inspections`, `GET /inspections/{id}`.

`GET /batches?batch_number=FLU` → `BATCH_ID`, status **`PENDING / UNRELEASED`**.

### 5.3 Un-released stock cannot be used
`GET /inventory?product_id=<PRODUCT_ID>` → `INVENTORY_ID`.
warehouse: `POST /stock-movements/issue` (body in 6.2) → `409 BATCH_NOT_RELEASED`.

### 5.4 21 CFR Part 11 release (e-signature)
`POST /batches/{BATCH_ID}/release`
```json
{"reauth_password": "<your password>", "signature_meaning": "FINAL_RELEASE", "release_notes": "CoA reviewed, all specs met"}
```
1. qa (the inspector) → **`403 CANNOT_APPROVE_OWN_WORK`** (inspector may not release).
2. Owner, wrong password → `401 SIGNATURE_REAUTH_FAILED` (logged as `UNAUTHORIZED_SIGNATURE_ATTEMPT`).
3. Owner, `"signature_meaning": "QUARANTINE_HOLD"` → `409 INVALID_SIGNATURE_MEANING`.
4. Owner, correct → `200`: batch `APPROVED / RELEASED`, signature with 64-char `snapshot_payload_hash`.
5. Release again → `409`.

### 5.5 Certificate of Analysis (WORM storage)
- Wait ~15 s (the worker issues it asynchronously), then `GET /certificates/{BATCH_ID}` →
  `issued: true`, `worm_protected: true`, `retain_until` ≈ 7 years ahead, `file_sha256`.
- `GET /certificates/{BATCH_ID}/download` → PDF opens.
- MinIO console → bucket `pharmatrace-certificates` → the PDF; try deleting it → refused (retention lock).

---

## Part 6 – Inventory operations

### 6.1 FEFO
`GET /inventory/fefo-recommendation?product_id=<PRODUCT_ID>&quantity=50` → allocation from the
earliest-expiring released batch (create a 2nd batch with an earlier expiry to see ordering).

### 6.2 Issue stock (as **warehouse**) – idempotency and concurrency
```json
POST /stock-movements/issue
{"inventory_id": "<INVENTORY_ID>", "quantity": 10, "reference_type": "DISPATCH",
 "reference_id": "11111111-1111-1111-1111-111111111111", "reason": "Dispatch to St. Mary hospital"}
```
1. Add header **`Idempotency-Key: issue-001`** (Swagger: use curl from the "Try it out" panel, or Postman).
   Send twice → both `201`, second has header `Idempotent-Replayed: true`, stock dropped by 10 **once**.
2. Same key, quantity 11 → `422 IDEMPOTENCY_KEY_REUSED`.
3. Add `"expected_version": 1` (an old version) → `409 CONCURRENCY_CONFLICT` with current version.
4. Quantity larger than available → `422 INVENTORY_INSUFFICIENT` with `details.available`.
5. Save the returned movement `id` as `ISSUE_ID`.

### 6.3 Return (as **warehouse**)
`POST /stock-movements/return` `{"issue_movement_id": "<ISSUE_ID>", "quantity": 4, "reason": "Unused at ward"}` → `201 RETURN`.
Returning 20 → `422 RETURN_EXCEEDS_ISSUE`.

### 6.4 Write-off with e-signature (as **manager**)
`POST /stock-movements/write-off`
```json
{"inventory_id": "<INVENTORY_ID>", "quantity": 2, "category": "DAMAGE", "reason": "Dropped tray", "reauth_password": "Team-Password-2026!"}
```
→ `201 DAMAGE`; `GET /inventory/{INVENTORY_ID}` → `quantity_damaged: 2`. As warehouse → `403`.

### 6.5 Views
`GET /inventory/summary`, `GET /inventory?low_stock=true`, `GET /inventory/{id}/movements`,
`GET /stock-movements?movement_type=ISSUE`, `GET /stock-movements/{id}`, `GET /warehouses/{id}/inventory`,
`GET /locations/{LOC_A}/inventory`, `GET /products/{id}/batches`, `GET /products/{id}/fefo?quantity=5`.

---

## Part 7 – Adjustments, transfers, approval workflow

### 7.1 Inventory adjustments
1. warehouse: `POST /inventory/adjustments` `{"inventory_id": "…", "actual_quantity": <current − 3>, "reason": "Cycle count"}`
   → small variance: **`COMPLETED` immediately**.
2. warehouse: same with current − 40 → **`PENDING`** (needs a second person).
3. warehouse: issue a few units now (stock keeps moving while it waits).
4. manager: `GET /approvals/pending` → listed (not shown to the requester). Approve via
   `POST /approvals/{id}/approve` `{"comments": "Verified"}`.
5. `GET /inventory/adjustments/{id}` → `COMPLETED`; stock = live balance − 40 (the units issued in step 3 were not overwritten).
6. Another large one → manager `POST /inventory/adjustments/{id}/reject` `{"comments": "Recount"}`.

### 7.2 Transfers
1. warehouse: `POST /transfers` `{"product_id": "…", "batch_id": "<BATCH_ID>", "source_location_id": "<LOC_A>", "destination_location_id": "<LOC_B>", "quantity": 20}` → `PENDING`.
2. warehouse: `POST /transfers/{id}/complete` → `409` (must be approved first).
3. warehouse: `POST /transfers/{id}/approve` → `403` (no permission / own request).
4. manager: `POST /transfers/{id}/approve` → `APPROVED`; warehouse: `/start` → `IN_TRANSIT`; `/complete` → `COMPLETED`.
5. `GET /stock-movements?batch_id=<BATCH_ID>` → two TRANSFER legs (−20 / +20).
6. Another transfer → manager rejects via `/approvals/{id}/reject` → transfer `CANCELLED`.

### 7.3 Approval comments
`POST /approvals/{id}/comment` `{"body": "Please attach the count sheet"}`, `GET /approvals/{id}/comments`.

---

## Part 8 – Batch quality actions and traceability

Do steps 1–2 on `BATCH_ID`. **Do the recall (step 3) on a separate batch** – recall is permanent,
and Part 9 still needs `BATCH_ID` in `LOC_A`. Quickest way to get one: repeat 4.1–5.4 with
`PO-2026-002`, receipt into `LOC_B`, batch `FLU-24-002`.

1. qa: `POST /batches/{id}/quarantine` `{"reauth_password": "…", "signature_meaning": "QUARANTINE_HOLD", "reason": "Deviation DEV-001"}`
   → `QUARANTINED`; inventory shows `quantity_quarantined`; FEFO excludes it; issuing → `409 BATCH_QUARANTINED`;
   transfer → `409 BATCH_QUARANTINED`.
2. qa: `POST /batches/{id}/lift-quarantine` with meaning `QUARANTINE_RELEASE` → back to `PENDING` (needs a new release, 5.4).
3. qa, on the **second** batch: `POST /batches/{id}/recall` with meaning `RECALL` → `RECALLED` (terminal). Mailpit: recall emails to everyone who can issue stock.
   Then try quarantine again → `409`. Return against an old issue → `409 BATCH_RECALLED`.
4. `GET /batches/{id}/genealogy` → supplier, PO, receipts, inspections, all signatures, locations, movement summary, transfers, excursions.
5. `GET /batches/{id}/movements`, `GET /batches/{id}/temperature`.
6. `POST /batches` (register a batch master ahead of stock), `PATCH /batches/{id}` while `PENDING` with a `reason`.

---

## Part 9 – Cold chain

1. warehouse: `POST /temperature/devices`
   `{"storage_location_id": "<LOC_A>", "device_identifier": "SENSOR-A1", "name": "Cold room A probe", "min_temperature": 2, "max_temperature": 8}`
   → copy **`api_key`** (shown once). `GET /temperature/devices/{id}` → no key.
2. Normal reading (no login needed, use curl):
   ```bash
   curl -X POST localhost:8000/api/v1/temperature/ingest -H "Content-Type: application/json" \
     -H "X-Device-API-Key: <api_key>" -d '{"device_identifier":"SENSOR-A1","temperature":5.2}'
   ```
   → `status: NORMAL`. Wrong key → `401`.
3. Fahrenheit spike: `{"device_identifier":"SENSOR-A1","temperature":57.2,"unit":"F"}` (= 14 °C)
   → `EXCURSION`. Then check:
   - `GET /temperature/excursions?status=OPEN` → severity `CRITICAL`
   - batches stored in LOC_A → `QUARANTINED` automatically
   - `GET /compliance/incidents` → a `TEMPERATURE_EXCURSION` incident
   - Mailpit → excursion alerts (CRITICAL also goes by SMS → see worker logs: `docker compose logs worker | grep sms`)
4. qa: `POST /temperature/excursions/{id}/investigate` `{"notes": "Door alarm log pulled"}` → `INVESTIGATING`.
5. qa: `POST /temperature/excursions/{id}/resolve` `{"resolution": "Seal replaced", "product_impact": "QUARANTINE_MAINTAINED"}`
   → `409 EXCURSION_ONGOING` (still out of range).
6. warehouse: manual normal reading `POST /temperature/records` `{"storage_location_id": "<LOC_A>", "temperature": 5}` → `source: MANUAL`.
7. qa: resolve again → `RESOLVED`. qa: `/close` → `403 CANNOT_APPROVE_OWN_WORK`; compliance: `/close` → `CLOSED`.
8. `GET /temperature/records?location_id=<LOC_A>`, `GET /temperature/excursions/{id}/records`,
   `PATCH /temperature/devices/{id}` `{"rotate_api_key": true}` → new key; old key now `401`.

---

## Part 10 – Compliance incidents and rules

As **compliance**:
1. `POST /compliance/incidents`
   `{"incident_type": "INVENTORY_MISMATCH", "severity": "MEDIUM", "reference_type": "INVENTORY", "reference_id": "<INVENTORY_ID>", "description": "Cycle count variance in cold room A"}` → `OPEN`.
2. `POST /compliance/incidents/{id}/assign` `{"assigned_to": "<qa user id>"}` → `ASSIGNED` (QA gets an email).
3. qa: `POST /compliance/incidents/{id}/resolve` `{"resolution_notes": "Mis-pick corrected"}` → `RESOLVED`.
4. qa: `/close` → `403`; compliance: `/close` → `CLOSED`; `PATCH` it → `409 INCIDENT_CLOSED`.
5. Rules: `POST /compliance/rules` `{"name": "Expiry 30d", "rule_type": "EXPIRY_WINDOW", "configuration": {"days_before_expiry": 30}}`
   → `/disable`, `/enable`, `DELETE` (= disable), `GET /compliance/rules`.

---

## Part 11 – Audit trail (ALCOA+)

As **compliance** (or Owner):
1. `GET /audit-ledger?action=STOCK_ISSUED` → entries with `request_id`, `ip_address`, `user_agent`,
   `previous_hash` → `current_hash` chain. `GET /audit-logs` (alias) returns the same.
2. `GET /audit-ledger/entity/BATCH/<BATCH_ID>` → full history of the batch.
3. `POST /audit-ledger/verify-integrity` → `verified: true`.
4. **Tamper test – do this on a throwaway organization, it permanently breaks that org's chain:**
   register a 2nd org (Part 13), do any action there, then:
   ```bash
   docker exec pharmatrace-postgres psql -U pharmatrace_admin -d pharmatrace_db -c \
     "UPDATE audit_ledger SET new_values='{\"forged\":true}' WHERE id=(SELECT max(id) FROM audit_ledger);"
   ```
   As that org's owner → `verify-integrity` → `verified: false` with `tampered_row_id`.
   Trigger the daily job now (Part 15) → a `CRITICAL DATA_INTEGRITY` incident appears and an alert email is sent.

---

## Part 12 – Reports, exports, API keys, ops

1. Reports (Owner): `GET /reports/summary`, `/inventory`, `/stock-movements`, `/expiry`, `/temperature`,
   `/compliance`, `/purchase-orders`, `/suppliers`, `/warehouses` → `200` with `rows`.
2. Export: `POST /reports/inventory/export` `{"format": "XLSX"}` → `202 PENDING` → after a few seconds
   `GET /reports/exports/{id}` → `COMPLETED` → `/download` opens in Excel. Also `POST /reports/export`
   `{"report_type": "AUDIT", "format": "CSV"}`.
3. API key: `POST /api-keys` `{"name": "ERP sync", "permissions": ["product.read", "inventory.read"]}` → copy `api_key`.
   ```bash
   curl localhost:8000/api/v1/products -H "X-API-Key: <api_key>"                 # 200
   curl -X POST localhost:8000/api/v1/products -H "X-API-Key: <api_key>" -d '{}'   # 403/422
   ```
   `DELETE /api-keys/{id}` → the key now gets `401`. Asking for a permission you lack → `403 PRIVILEGE_ESCALATION_BLOCKED`.
4. Ops: `GET /ops/outbox/stats` → mostly `PROCESSED`. `GET /ops/dlq` → normally empty
   (to see replay: stop RabbitMQ for ~10 min while doing actions, events fail and appear; start it, `POST /ops/dlq/{id}/replay`).

---

## Part 13 – Multi-tenant isolation

1. Register a 2nd organization (`license_number` `EU-GMP-0002`, different email) and log in as its owner.
2. Using IDs from organization 1: `GET /purchase-orders/{PO_ID}`, `GET /batches/{BATCH_ID}`,
   `POST /stock-movements/issue` on `INVENTORY_ID` → all **`404`** (never `403`, never data).
3. `GET /purchase-orders` → `total: 0`. Creating `PO-2026-001` in org 2 is allowed (numbers are per tenant).

---

## Part 14 – Notifications

As the QA user:
- `GET /notifications/unread/count`, `GET /notifications/unread`, `GET /notifications?type=APPROVAL_REQUIRED`
- `POST /notifications/{id}/read`, `POST /notifications/read-all`
- Mailpit should contain approval, excursion, recall and incident emails from the steps above.

---

## Part 15 – Background jobs (trigger them now instead of waiting for the schedule)

```bash
W="docker exec pharmatrace-worker celery -A app.workers.celery_app.celery_app call"
$W app.workers.monitoring_tasks.sweep_expiring_batches          # expired -> EXPIRED + 90/60/30/7-day warnings
$W app.workers.monitoring_tasks.check_low_stock                 # products at/below reorder level
$W app.workers.monitoring_tasks.check_temperature_excursions    # silent-sensor quarantine + offline devices
$W app.workers.monitoring_tasks.remind_pending_approvals
$W app.workers.monitoring_tasks.verify_audit_hash_chains
$W app.workers.monitoring_tasks.aggregate_compliance_metrics
$W app.workers.monitoring_tasks.weekly_compliance_summary
$W app.workers.monitoring_tasks.cleanup_expired_idempotency_keys
docker compose logs -f worker      # watch them run (JSON log lines)
```
Ideas to make them do something: create a product with `reorder_level` above its stock (low stock);
register a device and never send readings (offline after 30 min); receive a batch expiring in 5 days (7-day warning).

---

## Part 16 – Platform behaviour

- **Rate limiting:** 11 logins within a minute → `429 RATE_LIMITED` with `Retry-After`. Any API response
  shows `X-RateLimit-Limit/Remaining/Reset` headers.
- **Request correlation:** send header `X-Request-ID: my-test-123` on any call → the response echoes it, the
  audit entry has it, and `docker compose logs api | grep my-test-123` finds the log line.
- **Metrics:** `curl localhost:8000/metrics | grep -E "http_requests_total|domain_events_total"`;
  worker: `docker exec pharmatrace-worker python -c "import urllib.request as u;print(u.urlopen('http://localhost:9808').read().decode()[:2000])"`.
- **Grafana:** dashboard *PharmaTrace – Operations & Compliance* fills in while you test.
- **RabbitMQ UI → Queues:** `q.pharma.*` queues with DLX arguments; `q.pharma.dlx` has no consumer.
- **Validation errors:** send `{"quantity": -5}` anywhere → `422 VALIDATION_ERROR` listing the fields.

---

## Part 17 – Web console (http://localhost:3001)

The web console has its own, complete A–Z checklist: **[FRONTEND_TEST_GUIDE.md](FRONTEND_TEST_GUIDE.md)**.
It covers every screen, every action, every role, separation of duties, e-signatures, cold chain,
security behaviour, mobile and accessibility, plus a full lifecycle in a brand-new organization.

It also picks up the Part 1 checks that are easier to do in the browser:

| Part 1 step | Where in the frontend guide |
|---|---|
| 1.7 Account lockout | A.3.2 |
| 1.8 steps 4–6 Reset password | A.5 |
| 1.9 Change password | V.2 – V.4 |

Quick start (details in section 0 of that guide):
```bash
cd ~/pharmatrace/backend && ./start.sh                       # terminal 1
cd ~/pharmatrace/frontend && npm run preview                 # terminal 2 → http://localhost:3001
cd ~/pharmatrace/backend && .venv/bin/python scripts/seed_demo.py   # demo data, once
```
Logs: `backend/logs/backend.log` (all backend processes) and `frontend/logs/` (web server).

Frontend quality gates (no backend needed):
```bash
cd frontend
npm run typecheck && npm run lint && npm test && npm run build
```

---

## Reporting issues

For anything that does not match **Expect**, note: part/step number, user, request body, the full
response (including `request_id`). The request id lets us find the exact log line and audit entry.
