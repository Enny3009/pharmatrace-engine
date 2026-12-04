# PharmaTrace – Web Console Test Guide (A–Z)

A complete, hands-on test of everything the web console can do, screen by screen, role by role.
Each step has a checkbox and the result you should see. Tick it when it matches; when it does not,
write it in the **Issue log** at the end (step number, what you saw, a screenshot if useful).

The backend checks in `MANUAL_TEST_GUIDE.md` (Parts 0–16) test the API directly. This guide tests
the same platform the way a person uses it. You do not need Swagger or curl here, except in the
few steps marked **(terminal)**.

---

## Contents

- [0. Before you start](#0-before-you-start)
- [A. Sign-in, registration and passwords](#a-sign-in-registration-and-passwords)
- [B. Layout, navigation and look](#b-layout-navigation-and-look)
- [C. Role-based menus (one pass per role)](#c-role-based-menus-one-pass-per-role)
- [D. Dashboard](#d-dashboard)
- [E. Products and categories](#e-products-and-categories)
- [F. Warehouses and storage locations](#f-warehouses-and-storage-locations)
- [G. Suppliers and qualification](#g-suppliers-and-qualification)
- [H. Purchase orders](#h-purchase-orders)
- [I. Receiving and QA inspection](#i-receiving-and-qa-inspection)
- [J. Batches, release and electronic signatures](#j-batches-release-and-electronic-signatures)
- [K. Inventory, FEFO and stock movements](#k-inventory-fefo-and-stock-movements)
- [L. Transfers and cycle counts](#l-transfers-and-cycle-counts)
- [M. Approvals inbox](#m-approvals-inbox)
- [N. Cold chain: excursions, readings, sensors](#n-cold-chain-excursions-readings-sensors)
- [O. Compliance incidents and rules](#o-compliance-incidents-and-rules)
- [P. Audit trail and integrity](#p-audit-trail-and-integrity)
- [Q. Notifications and email](#q-notifications-and-email)
- [R. Reports and exports](#r-reports-and-exports)
- [S. System health (outbox and dead letters)](#s-system-health-outbox-and-dead-letters)
- [T. Users, roles and permissions](#t-users-roles-and-permissions)
- [U. API keys](#u-api-keys)
- [V. Account settings and sessions](#v-account-settings-and-sessions)
- [W. Full lifecycle in your own organization (end to end)](#w-full-lifecycle-in-your-own-organization-end-to-end)
- [X. Security behaviour](#x-security-behaviour)
- [Y. Errors, empty states, mobile and accessibility](#y-errors-empty-states-mobile-and-accessibility)
- [Z. Wrap-up](#z-wrap-up)
- [Issue log](#issue-log)

---

## 0. Before you start

### 0.1 Run the stack

Terminal 1, backend (infrastructure in Docker, API + worker + beat locally):
```bash
cd ~/pharmatrace/backend
./start.sh                      # or ./start.sh -d to run it in the background
```
Terminal 2, web console:
```bash
cd ~/pharmatrace/frontend
npm run preview                 # builds once (a few minutes), then fast: http://localhost:3001
```
`npm run dev` also works but builds each page the first time you open it, so first visits are slow.

- [ ] 0.1.1 `./start.sh` ends with `backend ready: API http://localhost:8000/api/v1/docs`.
- [ ] 0.1.2 http://localhost:3001 opens the sign-in page.

### 0.2 Demo data

The demo organization **Meridian Biologics (Demo)** holds records in every state, so every screen has
something to look at. If you have not created it yet:
```bash
cd ~/pharmatrace/backend && .venv/bin/python scripts/seed_demo.py
```

### 0.3 Accounts

Password for every demo account: **`PharmaDemo2026!`**

| Login | Role | Main use in this guide |
|---|---|---|
| `owner@meridian.example.com` | OWNER | everything, users, API keys, system health |
| `admin@meridian.example.com` | ADMIN | batch release, second approver |
| `inventory@meridian.example.com` | INVENTORY_MANAGER | counts, write-offs, adjustment approvals |
| `warehouse@meridian.example.com` | WAREHOUSE_STAFF | receiving, issuing, transfers, sensors |
| `warehouse2@meridian.example.com` | WAREHOUSE_STAFF | second operator |
| `procurement@meridian.example.com` | PROCUREMENT_OFFICER | suppliers, purchase orders |
| `qa@meridian.example.com` | QA_OFFICER | inspections, quarantine, supplier approval |
| `compliance@meridian.example.com` | COMPLIANCE_OFFICER | incidents, rules, excursions, recall |
| `manager@meridian.example.com` | MANAGER | PO and transfer approvals |
| `lab@meridian.example.com` | LAB_TECHNICIAN | QC sample issues |
| `auditor@meridian.example.com` | VIEWER | read-only |
| `former.employee@meridian.example.com` | deactivated | must not be able to sign in |

### 0.4 Two people at once

Many rules need a *second person* (separation of duties). Use two browsers, or one normal and one
private window, so two users are signed in at the same time. Sessions live in cookies, so a private
window is a fully separate session.

### 0.5 Helpful side tools

| Tool | URL | Use |
|---|---|---|
| Mailpit | http://localhost:8026 | every email the platform sends |
| MinIO console | http://localhost:9001 (`minioadmin` / `minioadmin_secure`) | certificates and export files |
| Backend log | `backend/logs/backend.log` | what the API and worker did |
| Frontend log | `frontend/logs/dev.log` or `frontend/logs/preview.log` | what the web server did |

### 0.6 Demo records you will meet

| Thing | Demo record | State |
|---|---|---|
| Batch | `MRV24E15` mRNA vaccine, `VAR24F03` varicella, `PCM24B11` paracetamol, `ADA24D02` adalimumab | released |
| Batch | `INS24C07` insulin | released, expires in about 3 weeks |
| Batch | `INS24C02` insulin (Dublin) | released, expires in about 8 weeks |
| Batch | `INS24C19` insulin | quarantined, lifted, then released again |
| Batch | `AMX24A01` amoxicillin | released, partially accepted (5,000 of 5,200) |
| Batch | `CART24G01` CAR-T | accepted, **awaiting release** |
| Batch | `CEF24H09` ceftriaxone | **quarantined** by QA |
| Batch | `ADA24D05` adalimumab (Dublin C-REF-02) | **quarantined automatically** by a temperature excursion |
| Batch | `OND24J05` ondansetron | **recalled** |
| Batch | `SAL24K12` saline | **rejected** |
| Batch | `IBU24L08` ibuprofen | **expired** |
| Purchase order | `PO-24001` received · `PO-24002/3/4` partially received · `PO-24010` draft · `PO-24011` pending approval · `PO-24012` rejected · `PO-24013` approved · `PO-24014`, `PO-24015` cancelled | |
| Supplier | Pacific API Traders pending · Baltic Pharma under review · Rapid Meds rejected · Coastal Medical suspended · four approved | |
| Excursion | Dublin C-REF-02 **open, critical** · Boston F-FRZ-02 investigating · RTP C-REF-04 resolved · RTP C-REF-03 closed | |

---

## A. Sign-in, registration and passwords

### A.1 Sign in and out
- [ ] A.1.1 Open http://localhost:3001 → you are sent to `/login`.
- [ ] A.1.2 Click **Sign in** with both fields empty → "Enter a valid email address" and "Password is required".
- [ ] A.1.3 Type a password, click the **eye** icon in the password field → the password becomes readable; click again → hidden. The eye button has the tooltip "Show password" / "Hide password".
- [ ] A.1.4 Sign in as `owner@meridian.example.com` with a wrong password → "Email or password is incorrect."
- [ ] A.1.5 Sign in with the correct password → you land on the dashboard, greeted "Good morning/afternoon/evening, Olivia".
- [ ] A.1.6 Account menu (top right, initials **OC**) shows the email and "Meridian Biologics (Demo)". Choose **Sign out** → back on `/login`.
- [ ] A.1.7 Press the browser **Back** button after signing out → you are not shown the dashboard again (you end on `/login`).
- [ ] A.1.8 While signed in, open http://localhost:3001/login → you are sent to `/dashboard` instead.

### A.2 Deep link after sign-in
- [ ] A.2.1 Sign out. Open http://localhost:3001/batches?quality_status=QUARANTINED → you are sent to `/login?next=...`.
- [ ] A.2.2 Sign in → you land on the Batches page, not the dashboard.

### A.3 Refused sign-ins
- [ ] A.3.1 `former.employee@meridian.example.com` → "This account is deactivated. Contact your administrator."
- [ ] A.3.2 **Lockout** (Part 1.7). Use `warehouse2@meridian.example.com` (not the owner): wrong password 5 times → "Too many failed attempts. This account is temporarily locked." The correct password is also refused for 15 minutes.
- [ ] A.3.3 **Rate limit.** More than 10 sign-in attempts within a minute from your machine → "Too many sign-in attempts from this network. Wait a minute and try again." (A.3.2 may already trigger this; wait a minute before continuing.)

### A.4 Register a new organization
- [ ] A.4.1 On `/login` click **Register your site**.
- [ ] A.4.2 Submit the empty form → each field shows "Required" (or the length rule).
- [ ] A.4.3 Mismatched passwords → "Passwords do not match". A password under 12 characters → "At least 12 characters". Both password fields have the eye toggle.
- [ ] A.4.4 Register **Northwind Pharma Test** with your own test email (any address; mail goes to Mailpit) → you are signed in as its owner, on an empty dashboard.
- [ ] A.4.5 Registering again with the same email → a clear error, no second account.

Keep this organization: section **W** uses it for a full lifecycle from nothing.

### A.5 Forgot and reset password (Part 1.8 steps 4–6)
- [ ] A.5.1 Sign out. **Forgot password?** → enter the email from A.4.4 → a confirmation that says an email is on its way.
- [ ] A.5.2 Do the same with an email that does not exist → the **same** confirmation (no account enumeration).
- [ ] A.5.3 Mailpit → "Reset your PharmaTrace password" → the link opens `http://localhost:3001/reset-password?token=...`.
- [ ] A.5.4 Mismatched passwords → "Passwords do not match." Under 12 characters → "Use at least 12 characters."
- [ ] A.5.5 Set a valid new password → you are sent to sign in with a message that the password was reset. Sign in with the new password.
- [ ] A.5.6 Open the same email link again and try → "Reset failed" style error: the token is single use.
- [ ] A.5.7 If a second browser was signed in as this user before the reset, its next action sends it to `/login` (all sessions were revoked).

Password change from Settings (Part 1.9) is in section **V**.

---

## B. Layout, navigation and look

Signed in as **owner**.

- [ ] B.1 The left sidebar shows groups: Overview, Operations, Procurement, Quality & compliance, Master data, Insights, Administration.
- [ ] B.2 The current page is highlighted in the sidebar; it stays highlighted on detail pages (e.g. a batch page keeps **Batches** highlighted).
- [ ] B.3 Every sidebar link opens its page without an error screen (click all 16).
- [ ] B.4 Theme button (sun / moon / monitor icon, top bar) cycles light → dark → system. Every page stays readable in dark mode: check the dashboard charts, tables and dialogs.
- [ ] B.5 Reload the page → the chosen theme is remembered.
- [ ] B.6 Page titles: each page has a heading and a one-line description under it.
- [ ] B.7 Tables: long lists page or scroll; numbers are right-aligned; status badges are coloured (green good, red blocked/danger, amber warning).

---

## C. Role-based menus (one pass per role)

Sign in as each user and compare the sidebar. Menus are a convenience; the API blocks the rest anyway
(section **X** proves that).

| Role (login) | Must see | Must **not** see |
|---|---|---|
| OWNER, ADMIN | all 16 items | – |
| MANAGER (`manager@`) | everything except **System health**, **API keys** | System health, API keys |
| INVENTORY_MANAGER, QA_OFFICER, COMPLIANCE_OFFICER | everything except the three below | System health, Users & roles, API keys |
| VIEWER (`auditor@`) | Dashboard, Inventory, Batches, Receiving, Transfers & counts, Purchase orders, Suppliers, Approvals, Cold chain, Compliance, Products, Warehouses, Reports | Audit trail, System health, Users & roles, API keys |
| WAREHOUSE_STAFF (`warehouse@`) | Dashboard, Inventory, Batches, Receiving, Transfers & counts, Purchase orders, Approvals, Cold chain, Products, Warehouses | Suppliers, Compliance, Audit trail, Reports, System health, admin pages |
| PROCUREMENT_OFFICER (`procurement@`) | Dashboard, Inventory, Receiving, Transfers & counts, Purchase orders, Suppliers, Approvals, Products, Warehouses, Reports | Batches, Cold chain, Compliance, Audit trail, System health, admin pages |
| LAB_TECHNICIAN (`lab@`) | Dashboard, Inventory, Batches, Transfers & counts, Cold chain, Products | everything else |

- [ ] C.1 OWNER
- [ ] C.2 ADMIN
- [ ] C.3 MANAGER
- [ ] C.4 INVENTORY_MANAGER
- [ ] C.5 QA_OFFICER
- [ ] C.6 COMPLIANCE_OFFICER
- [ ] C.7 VIEWER
- [ ] C.8 WAREHOUSE_STAFF
- [ ] C.9 PROCUREMENT_OFFICER
- [ ] C.10 LAB_TECHNICIAN
- [ ] C.11 For each role, the dashboard opens without an error screen (tiles the role cannot read may be empty).
- [ ] C.12 Buttons follow permissions too. As **auditor** (VIEWER): no **New product**, **New PO**, **New supplier**, **Raise incident**, row-action menus offer only **Movement history**, and batch pages show no Release / Quarantine / Recall buttons.

---

## D. Dashboard

Signed in as **owner** (demo org).

- [ ] D.1 Eight tiles: Units on hand, Expiring ≤ 30 days (at least 1: `INS24C07`), Quarantined batches (at least 2), Expired with stock (at least 1), Open incidents, Open excursions, Pending approvals (at least 3), Open purchase orders. Under them, a "qualified suppliers" count.
- [ ] D.2 **Stock by time to expiry** chart has bars in more than one bucket; hovering a bar shows the value.
- [ ] D.3 **Stock by warehouse** shows WH-BOS, WH-DUB and WH-RTP, with the quarantined part shown separately.
- [ ] D.4 **Open temperature excursions** lists the critical Dublin excursion (about 14 °C, allowed 2…8 °C) with a "Critical" badge.
- [ ] D.5 **Waiting for your decision** lists pending requests (purchase order, transfer, adjustment).
- [ ] D.6 Do something elsewhere (e.g. approve a request in **M**), come back → the numbers have changed.
- [ ] D.7 In your empty organization (A.4.4) the dashboard shows friendly empty states ("No warehouses yet", "Nothing to approve", "Cold chain is within range"), not errors.

---

## E. Products and categories

**Products** page, signed in as **owner**.

### E.1 Browse
- [ ] E.1.1 11 demo products are listed with SKU, dosage form and storage condition.
- [ ] E.1.2 Search "insulin" → only the insulin product. Search by SKU `SKU-ADA-40` → adalimumab.
- [ ] E.1.3 Filter by Category "Vaccines" → the two vaccines. Filter Storage "Frozen" or "Ultra-low" → the matching products. Clear the filters → all again.
- [ ] E.1.4 Cold-chain products show a cold-chain marker; ambient ones do not.

### E.2 Create
- [ ] E.2.1 **New product** → submit empty → validation errors on the required fields.
- [ ] E.2.2 Create `SKU-TEST-001` "Test Vaccine 10 mcg", dosage form Vial, storage Refrigerated 2–8 °C, Min 2, Max 8, reorder level 50, category Vaccines → "Product created" and it appears in the list.
- [ ] E.2.3 Try Min °C higher than Max °C → refused with a clear message.
- [ ] E.2.4 Create a product with an SKU that already exists → refused, the form stays open with your data.

### E.3 Edit and deactivate
- [ ] E.3.1 **Edit** the test product → SKU and dosage form cannot be changed (they are locked); change the name → "Product updated".
- [ ] E.3.2 **Deactivate** the test product (no stock) → confirmation dialog: "Blocked while stock is on hand…" → "Product deactivated"; it shows as inactive / disappears from the active filter.
- [ ] E.3.3 Try to deactivate a product that has stock (e.g. Panadol) → refused with a message explaining stock is on hand.

### E.4 Categories tab
- [ ] E.4.1 Six demo categories. **New category** "Dermatology" → "Category saved".
- [ ] E.4.2 Edit its description → saved. Deactivate it → "Category deactivated".
- [ ] E.4.3 As **warehouse@** (read-only on products): the tab shows the list but no New / Edit / Deactivate buttons.

---

## F. Warehouses and storage locations

**Warehouses** page, **owner**.

- [ ] F.1 Three warehouse cards: WH-BOS (Boston), WH-RTP (Durham), WH-DUB (Dublin), each with address and site manager.
- [ ] F.2 Open WH-BOS → its locations panel lists six locations with their temperature zones (ambient, refrigerated, frozen) and capacities.
- [ ] F.3 **+ Location** → create `TEST-01`, zone T, shelf 01, bin 01, temperature zone Refrigerated, capacity 100 → "Location saved".
- [ ] F.4 Create a location with a code that already exists in this warehouse → refused.
- [ ] F.5 **Edit** `TEST-01` (change its name) → saved. **Deactivate** it → "Location deactivated".
- [ ] F.6 **New warehouse** `WH-TST` "Test Site", country `US` → "Warehouse created". Country must be a 2-letter code: try "Germany" → refused.
- [ ] F.7 Deactivate `WH-TST` → "Warehouse deactivated"; the status filter separates active and inactive warehouses.
- [ ] F.8 Try to deactivate WH-BOS (holds stock) → refused: the warehouse is not empty.

---

## G. Suppliers and qualification

**Suppliers** page.

### G.1 Browse (owner)
- [ ] G.1.1 Eight suppliers. Qualification badges: Approved (4), Pending (Pacific), Under review (Baltic), Rejected (Rapid); Coastal shows status **Suspended**.
- [ ] G.1.2 Search "SUP-BLT" → Baltic only. Filter Qualification "Rejected" → Rapid only. Filter Status "Suspended" → Coastal only.

### G.2 Create (procurement@)
- [ ] G.2.1 **New supplier** `SUP-TST` "Test Supplies Ltd", country `GB` → "Supplier SUP-TST created; pending qualification".
- [ ] G.2.2 Duplicate supplier code → refused.

### G.3 Qualification workflow (qa@)
- [ ] G.3.1 On `SUP-TST`: **Start review** (comment) → status Under review.
- [ ] G.3.2 **Approve** with evidence comment → Approved.
- [ ] G.3.3 On Pacific (pending): **Reject** → Rejected; then **Start review** again → Under review (rework is possible).
- [ ] G.3.4 As **procurement@**: approve / reject buttons are not offered (needs `supplier.approve`).

### G.4 Suspension (compliance@ or owner)
- [ ] G.4.1 **Suspend** `SUP-TST` with a reason → status Suspended.
- [ ] G.4.2 As procurement, try a **New PO** for `SUP-TST` → it is not offered / the PO is refused ("only approved, active suppliers").
- [ ] G.4.3 **Reactivate** `SUP-TST` → Active again.
- [ ] G.4.4 **Deactivate** a supplier with no orders → it is deactivated (history kept).

---

## H. Purchase orders

**Purchase orders** page.

### H.1 Browse (owner)
- [ ] H.1.1 Statuses visible: Draft, Pending approval, Approved, Partially received, Received, Rejected, Cancelled.
- [ ] H.1.2 Filter by status and by supplier; clear filters.
- [ ] H.1.3 Open `PO-24001` → lines, summary with totals, and its goods receipts.

### H.2 Create and edit a draft (procurement@)
- [ ] H.2.1 **New PO** → the supplier list only offers **approved, active** suppliers (no Pacific, Rapid, Coastal, Baltic).
- [ ] H.2.2 Supplier Helix, PO number `PO-TEST-01`, expected delivery next week, **Add line** ×2 (Spikevax 100 @ 19.50; Varicella 50 @ 41) → **Create draft** → "Draft PO-TEST-01 created".
- [ ] H.2.3 Same PO number again → refused ("already exists").
- [ ] H.2.4 On the draft: add a third line (product, qty, unit cost, **Add**), then remove it (bin icon). Removing the very last line is refused.
- [ ] H.2.5 **Delete draft** on a second throwaway draft → "Draft deleted".

### H.3 Submit and approve (two people)
- [ ] H.3.1 procurement@: **Submit** `PO-TEST-01` → "Submitted for approval"; status Pending approval; lines can no longer be edited.
- [ ] H.3.2 procurement@ (the creator): **Approve** is disabled with the hint "You created this PO: another person must approve it".
- [ ] H.3.3 manager@: open it → **Approve** with comments → status Approved.
- [ ] H.3.4 `PO-24011` (pending): manager@ **Reject** with comments → Rejected. (Or leave it for section **M**.)
- [ ] H.3.5 Cancel `PO-24013` (approved, nothing received) with **Cancel PO** and a reason → Cancelled.
- [ ] H.3.6 `PO-24002` (partially received): **Cancel PO** is refused because goods were received.

### H.4 Receive goods (warehouse@)
- [ ] H.4.1 On `PO-TEST-01` click **Receive goods** → pick warehouse WH-RTP, receipt number `GRN-TEST-01`, for Spikevax pick location `U-ULT-02` and quantity 100 → **Log receipt** → "Receipt GRN-TEST-01 logged; awaiting QA inspection".
- [ ] H.4.2 Try receiving more than was ordered (e.g. 200 Varicella) → refused: "Delivery exceeds the ordered quantity".
- [ ] H.4.3 The PO's **Goods receipts** card lists `GRN-TEST-01` (Pending).

---

## I. Receiving and QA inspection

**Receiving** page.

### I.1 Browse (owner)
- [ ] I.1.1 Receipts in every state: Pending, Inspected, Accepted, Partially accepted, Rejected. Filter by status and warehouse.
- [ ] I.1.2 Open the **Partially accepted** receipt (amoxicillin) → line shows 5,200 received, 5,000 accepted, 200 rejected; inspection result Conditional with notes.
- [ ] I.1.3 Open a **Rejected** receipt → the failed inspection or the rejection reason is shown.

### I.2 Separation of duties
- [ ] I.2.1 As **warehouse@** (who received `GRN-TEST-01`): no Inspect / Accept buttons (no `inspection.perform`).
- [ ] I.2.2 As **owner**, receive another small delivery on any approved PO, then try to **Inspect** it as the same owner → refused: the person who received the goods cannot inspect them.

### I.3 Inspect and accept (qa@)
- [ ] I.3.1 Open `GRN-TEST-01` → **Inspect** → result Passed, observations → **Record result** → "Inspection recorded"; status Inspected.
- [ ] I.3.2 **Accept** → batch number `MRV-TEST-01`, lot `LOT-T1`, manufacturing date 3 months ago, **expiry date in the past** → refused (expired material cannot be accepted).
- [ ] I.3.3 Fix the expiry (next year), set accepted quantity 95 of 100 → **Accept** → "Partially accepted; rejected units recorded".
- [ ] I.3.4 The new batch `MRV-TEST-01` appears under **Batches** as Pending / Unreleased.

### I.4 Fail and reject
- [ ] I.4.1 Inspect the demo **Pending** receipt (amoxicillin, Dublin) with result **Failed** → "Inspection failed: receipt rejected"; no stock is created.
- [ ] I.4.2 On the demo **Inspected** receipt (adalimumab 100, conditional), choose **Reject** with a reason → "Receipt rejected".

---

## J. Batches, release and electronic signatures

**Batches** page.

### J.1 Browse (owner)
- [ ] J.1.1 Filter Quality status: Approved, Pending, Quarantined, Recalled, Rejected, Expired: each shows the demo batches from 0.6.
- [ ] J.1.2 Filter Release status Released / Unreleased. Search `INS24C` → the three insulin batches.
- [ ] J.1.3 Expiry window filter (e.g. ≤ 30 days) → `INS24C07`.

### J.2 Batch detail (open `MRV24E15`)
- [ ] J.2.1 **Status** card: quality, release, manufactured and expiry dates; **Quantities** card: received / available / held.
- [ ] J.2.2 **Certificate of Analysis** card shows it is stored with a WORM lock; **Open certificate (PDF)** opens the PDF in a new tab.
- [ ] J.2.3 **Traceability** tab: origin (supplier, PO, inspection) and **Where it is now** (location and quantity).
- [ ] J.2.4 **Signatures** tab: the FINAL_RELEASE signature with signer, meaning, time and notes.
- [ ] J.2.5 **Temperature** tab: readings from the location(s) that held the batch; "No excursions" for this batch.
- [ ] J.2.6 Open `ADA24D05` → Temperature tab lists the Dublin excursion that quarantined it, and the reason mentions automatic cold-chain quarantine.
- [ ] J.2.7 Open `INS24C19` → Signatures tab shows release, quarantine hold, hold lifted, release again, in order.

### J.3 Release with an e-signature
- [ ] J.3.1 As **qa@** open `MRV-TEST-01` (QA inspected it) → **Release** → sign with the correct password → refused: the inspector cannot release (separation of duties).
- [ ] J.3.2 As **admin@** → **Release** → the dialog shows meaning "Final release", needs release notes and your password (eye toggle available).
- [ ] J.3.3 Wrong password → "Password incorrect. The failed attempt has been recorded in the audit trail."
- [ ] J.3.4 Correct password → "Final batch release: signed and recorded"; status Approved / Released; the CoA card fills in shortly after (generated in the background; refresh after a few seconds).
- [ ] J.3.5 Release `CART24G01` (pending demo batch) as **admin@** the same way.

### J.4 Quarantine, lift, recall, reject (qa@ / compliance@)
- [ ] J.4.1 **Quarantine** `MRV-TEST-01` with a reason (at least 5 characters; shorter → "Give a reason of at least 5 characters.") → status Quarantined; its stock moves to "held".
- [ ] J.4.2 Try to issue it from Inventory → not possible (not issuable).
- [ ] J.4.3 **Lift hold** → status back to **Pending**; the dialog said it must be released again. Release it again as admin@.
- [ ] J.4.4 **Recall** `MRV-TEST-01` (compliance@) → warning that it is permanent → status Recalled; no more actions offered.
- [ ] J.4.5 **Reject** the still-quarantined `CEF24H09` → Rejected, permanent.
- [ ] J.4.6 Every action in J.3–J.4 appears in that batch's **Signatures** tab.

---

## K. Inventory, FEFO and stock movements

**Inventory** page.

### K.1 Browse (owner)
- [ ] K.1.1 Tiles: On hand, Available, Quarantined units, Low-stock products.
- [ ] K.1.2 Filters: Warehouse, Product, Batch status, Low stock. Combine Warehouse WH-DUB + Batch status Quarantined → the auto-quarantined `ADA24D05`.
- [ ] K.1.3 A filter combination with nothing in it → "No stock matches these filters".

### K.2 FEFO allocation
- [ ] K.2.1 **FEFO allocation** → product Insulin Glargine, quantity 500 → the plan picks the **earliest-expiring released** batch first (`INS24C07`), then the next; quarantined or expired batches are never suggested.
- [ ] K.2.2 Ask for more than exists → "Shortfall" with the missing amount. A coverable amount → "Fully covered".
- [ ] K.2.3 A product with no issuable stock (ceftriaxone) → "No issuable stock".

### K.3 Issue, history, return (warehouse@)
- [ ] K.3.1 Row menu (…) on `PCM24B11` → **Issue stock** → quantity 100, purpose Dispatch, reason → **Issue** → "Issued 100 units"; Available drops by 100.
- [ ] K.3.2 Issue more than available → refused with a clear message.
- [ ] K.3.3 Row menu on the **expired** `IBU24L08` or **recalled** `OND24J05` → issuing is not offered or is refused.
- [ ] K.3.4 **Movement history** on `PCM24B11` → receipt, issues, write-off and adjustment, each with user and time.
- [ ] K.3.5 As **lab@**: issue 2 units of `MRV24E15` with purpose QC sample → works (lab technicians may issue).

### K.4 Write-off (inventory@)
- [ ] K.4.1 **Write off…** on `PCM24B11` → quantity 10, category Damage, reason, password → **Sign write-off** → "Write-off signed and recorded".
- [ ] K.4.2 Wrong password → refused; nothing is written off.
- [ ] K.4.3 As **warehouse@** the Write off item is not in the menu.

---

## L. Transfers and cycle counts

### L.1 Cycle counts (warehouse@ on Inventory, decided on **Transfers & counts → Count adjustments**)
- [ ] L.1.1 **Record count** on `PCM24B11` with a counted quantity **5 below** the system → "Count applied" (small difference, applied at once).
- [ ] L.1.2 **Record count** with a difference of **10 units or more** → "Variance above threshold: sent for second-person approval".
- [ ] L.1.3 **Count adjustments** tab: your new request is Pending; as warehouse@ the approve / reject buttons are disabled for your own request.
- [ ] L.1.4 As **inventory@**: **Approve** it with a comment → "Approve adjustment: done"; stock changes. Reject another one → Rejected, stock unchanged.
- [ ] L.1.5 Demo adjustments show Completed, Pending (mRNA, −30) and Rejected.

### L.2 Transfers
- [ ] L.2.1 As **warehouse@**, Inventory row menu on `VAR24F03` → **Transfer…** → destination Boston F-FRZ-02, quantity 10 → **Request transfer** → "Transfer requested: awaiting approval".
- [ ] L.2.2 Try transferring a quarantined batch (e.g. `ADA24D05`) → refused.
- [ ] L.2.3 **Transfers** tab: your request is Pending; **Approve** is disabled for you ("Another person must approve your request").
- [ ] L.2.4 As **manager@**: Approve → Approved. As **warehouse@**: **Start** → In transit; **Complete** → "Transfer completed: stock moved"; Inventory shows the stock at the new location.
- [ ] L.2.5 Demo transfers: the Approved paracetamol transfer can be **Started**; the In-transit insulin transfer can be **Completed**; the Pending mRNA transfer can be **cancelled** (X) with a reason.
- [ ] L.2.6 Status filter separates Pending / Approved / In transit / Completed / Cancelled.

---

## M. Approvals inbox

**Approvals** page.

- [ ] M.1 As **manager@**: **Assigned to me** lists requests you can decide; **All requests** shows history (approved, rejected) of type Purchase order, Stock transfer, Inventory adjustment.
- [ ] M.2 Filter by status and by type.
- [ ] M.3 Open `PO-24011` (if still pending) with **Review** → the **Discussion** shows the demo comment thread (manager asks about split delivery, procurement answers).
- [ ] M.4 Post a comment → it appears in the thread with your name and time.
- [ ] M.5 Try to approve without decision comments → not allowed ("Required").
- [ ] M.6 Approve with comments → "Request approved"; the PO page now shows Approved.
- [ ] M.7 As **procurement@** (who requested it), open one of their own pending requests → cannot approve or reject it.
- [ ] M.8 Deciding from here and deciding on the entity's own page give the same result (try one adjustment each way).
- [ ] M.9 When nothing is left: "Nothing waiting on you".

---

## N. Cold chain: excursions, readings, sensors

**Cold chain** page.

### N.1 Excursions tab (compliance@)
- [ ] N.1.1 Four demo excursions: Open (critical, Dublin C-REF-02), Investigating (Boston F-FRZ-02), Resolved (RTP C-REF-04), Closed (RTP C-REF-03). Filter by status and severity.
- [ ] N.1.2 Open the critical one → a chart of the readings around the event, allowed range, peak temperature, duration.
- [ ] N.1.3 **Start investigation** with notes (5+ characters; shorter keeps the button disabled) → status Investigating.
- [ ] N.1.4 **Resolve** with root cause and product impact **Quarantine maintained** → Resolved; `ADA24D05` stays quarantined.
- [ ] N.1.5 As compliance@ (who resolved it), **Close excursion** → refused (separation of duties). As **qa@** → Closed.
- [ ] N.1.6 Resolving another excursion with impact **No impact** lifts the automatic hold on its batches (hint: "NO_IMPACT lifts the automatic hold").

### N.2 Readings tab (warehouse@)
- [ ] N.2.1 24 hours of readings per location; filter by location.
- [ ] N.2.2 **Manual reading** at Boston C-REF-01: 5 °C → "Reading recorded". Then 72 °F at an ambient location → recorded (converted to °C).
- [ ] N.2.3 Manual reading of **12 °C** at an **empty** refrigerated location (e.g. RTP C-REF-03) → "Out-of-range reading: excursion opened"; it appears in the Excursions tab.

### N.3 Sensors tab (warehouse@)
- [ ] N.3.1 11 sensors with last reading and last-seen time.
- [ ] N.3.2 **Register sensor** at Boston A-AMB-02, identifier `TL-TEST-01` → a dialog shows the **device API key once** with a ready-made curl command; **Copy key** → "Copied". Click "I've stored the key".
- [ ] N.3.3 **(terminal)** Run the shown curl command (temperature 21) → the sensor's last reading becomes 21 °C and the reading appears in the Readings tab.
- [ ] N.3.4 **Rotate key** → a new key is shown; the old key now fails in curl (401).
- [ ] N.3.5 **Edit** the sensor's display name → "Device updated". **Retire** it → "Sensor retired".

---

## O. Compliance incidents and rules

**Compliance** page.

### O.1 Incidents (compliance@)
- [ ] O.1.1 Statuses: Open (including automatic ones raised by excursions), Assigned, Resolved, Closed. Filter by status, severity, type.
- [ ] O.1.2 Open the automatic excursion incident → its description names the location, temperature and the quarantined batch.
- [ ] O.1.3 **Raise incident** → type Inventory mismatch, severity Medium, related record type Batch, related record ID = a batch ID (copy from a batch page URL), description → "Incident raised".
- [ ] O.1.4 **Assign** it to Hannah Fischer (QA) with a note → Assigned.
- [ ] O.1.5 **Resolve** with root cause and CAPA (10+ characters) → Resolved.
- [ ] O.1.6 **Close incident** as compliance@ (the resolver) → refused: "The person who resolved an incident cannot also verify and close it." As **qa@** → Closed.
- [ ] O.1.7 The demo Resolved incident (Unapproved supplier) can be closed by qa@ the same way.

### O.2 Rules
- [ ] O.2.1 Six rules, one disabled (Block transfers of quarantined stock).
- [ ] O.2.2 **New rule** with invalid JSON configuration → "Invalid JSON"; with `[1,2]` → "Configuration must be a JSON object".
- [ ] O.2.3 Valid rule → "Rule created". **Edit** → "Rule updated". Disable / enable → "<name> disabled/enabled". **Delete** → "Rule deleted".
- [ ] O.2.4 As **qa@** (no `compliance.rules.manage`): rules are listed but cannot be changed.

---

## P. Audit trail and integrity

**Audit trail** page, **owner**.

- [ ] P.1 Newest entries first: user, action, entity, time. Your own actions from this guide are there.
- [ ] P.2 Click an entry → old vs. new values side by side (diff).
- [ ] P.3 Filters: Entity type (e.g. Batch), Action (e.g. `batch.released`), User, Request ID, From date. **Clear filters** resets them.
- [ ] P.4 Click "Show this entity's full history" on a batch entry → every change to that batch in order.
- [ ] P.5 **Verify hash chain** → green "Chain intact · N" with the number of records checked.
- [ ] P.6 Failed signature attempts (J.3.3) are visible in the trail.
- [ ] P.7 As **auditor@** (VIEWER) the page is not available; as **qa@** it is, and Verify is offered (`audit.verify`).

---

## Q. Notifications and email

- [ ] Q.1 The bell shows an unread count; opening it lists recent notifications with severity badges and "View all notifications".
- [ ] Q.2 **Mark all read** in the bell → the count goes to 0 ("You are all caught up").
- [ ] Q.3 **Notifications** page: filter by read state and severity; **Mark read** on one; **Mark all read**.
- [ ] Q.4 Trigger a new event (e.g. recall a test batch, or open an excursion) → within about 30 seconds the bell count rises for the users who should hear about it (sign in as one of them).
- [ ] Q.5 Mailpit has the matching emails for critical events (recall, excursion) and the password-reset emails from section A.

---

## R. Reports and exports

**Reports** page, **inventory@** or **owner**.

- [ ] R.1 Eight reports: Inventory valuation, Stock movements, Expiry exposure, Temperature excursions, Compliance incidents, Purchasing, Supplier performance, Warehouse utilisation. Each shows data for the demo org.
- [ ] R.2 Filters (From/To, Warehouse, Product, Supplier) change the results; impossible filters → "No data for these filters". **Refresh** reloads.
- [ ] R.3 **CSV** export → "Export queued: it will appear under “Your exports” when ready". It moves from Pending/Processing to Completed.
- [ ] R.4 **Excel** export → same; the downloaded `.xlsx` opens in Excel / LibreOffice with the same rows as the screen.
- [ ] R.5 **Your exports** lists the six demo exports (Completed) and yours; **Download** works for each.
- [ ] R.6 As **procurement@**: reports are readable but export buttons are missing (no `report.export`).

---

## S. System health (outbox and dead letters)

**System health** page, **owner** only.

- [ ] S.1 Tiles: Pending, Published, Dead-lettered, Oldest pending (relay lag). Pending stays near 0 and Published grows as you work.
- [ ] S.2 **Dead-letter queue** normally reads "Dead-letter queue is empty. Every event was delivered."
- [ ] S.3 **(optional, terminal)** Simulate a broker outage: `docker compose stop rabbitmq`, do a few actions in the console (e.g. issue stock), watch **Pending** rise; `docker compose start rabbitmq` → within a minute Pending drains back to 0. The actions themselves still succeed during the outage (that is the point of the outbox).
- [ ] S.4 If any events are dead-lettered: **Replay** one → "Re-queued <event>"; **Replay all** for an event type.

---

## T. Users, roles and permissions

**Users & roles**, **owner**.

### T.1 Users
- [ ] T.1.1 12 demo users; search by name or email; filter by role and status (one inactive: Victor Hale).
- [ ] T.1.2 **Add user** → temporary password shorter than 12 characters or without a symbol → refused. Valid → "<name> added as <role>". The password field has the eye toggle.
- [ ] T.1.3 Sign in as the new user in a private window → works; menus match their role (section C).
- [ ] T.1.4 Change their role → "<name> is now <role>"; after they sign in again their menu changes.
- [ ] T.1.5 **Deactivate** them with a reason → the dialog warns they are signed out everywhere → their private window is sent to `/login` on its next action, and sign-in is refused.
- [ ] T.1.6 **Reactivate** → they can sign in again.
- [ ] T.1.7 As **manager@** (`user.read` only): the users list is visible, but no Add user / Deactivate / role change.

### T.2 Roles and permissions
- [ ] T.2.1 **Roles & permissions** tab: the 10 built-in roles; built-in roles are read-only ("Create a custom role to tailor permissions").
- [ ] T.2.2 **Custom role** "Night Shift" → stored as `NIGHT_SHIFT`. Tick `inventory.read` and `temperature.read` → **Save** → "Permissions saved; affected users must sign in again".
- [ ] T.2.3 Give a test user this role → after signing in they see only Dashboard, Inventory, Transfers & counts and Cold chain.
- [ ] T.2.4 **Delete** the role while a user has it → disabled. Move the user to another role → Delete works → "Role deleted".

---

## U. API keys

**API keys**, **owner**.

- [ ] U.1 Demo keys: "ERP integration (read-only)", "BI dashboard" active, "Legacy WMS bridge" revoked; prefixes only, never the full key.
- [ ] U.2 **New key** "Test sync", expiry 30 days, a few permissions → **Create key** → "Copy your new key" dialog shows it **once**; **Copy key** → "Copied"; **Done**.
- [ ] U.3 Reopen the page → the full key is no longer visible anywhere.
- [ ] U.4 **(terminal)** `curl -H "X-API-Key: <key>" http://localhost:8000/api/v1/products` → 200 with the demo products (if you gave the key `product.read`).
- [ ] U.5 **Revoke** it → "Test sync revoked"; the same curl now returns 401.

---

## V. Account settings and sessions

Account menu → **Account settings**.

- [ ] V.1 **Profile**: change first name and mobile (`+14155550100`) → "Profile updated"; the name in the top bar changes. An invalid phone (`12345`) → refused with the E.164 hint.
- [ ] V.2 **Password** (Part 1.9): each rule shows a message: "At least 12 characters", "Add a lowercase letter", "Add an uppercase letter", "Add a digit", "Add a symbol", "Passwords do not match". All three fields have the eye toggle.
- [ ] V.3 Wrong current password → "Could not change password" (or a more specific message).
- [ ] V.4 Valid change → "Password changed. Please sign in again." → sign in with the new password. (Use a test user, or change the demo password back afterwards so the table in 0.3 stays true.)
- [ ] V.5 **Sessions**: sign in as the same user in a second browser → in the first, **Sign out everywhere** → "Signed out of all devices" → the second browser's next action sends it to `/login`.

---

## W. Full lifecycle in your own organization (end to end)

In the **Northwind Pharma Test** organization from A.4.4, starting from nothing. This proves a
new customer can do everything without seed data. Use the owner plus users you create.

- [ ] W.1 Users: create a Procurement officer, a Warehouse operator, a QA officer, a Manager and a Compliance officer (T.1.2).
- [ ] W.2 Master data: one warehouse with an ambient and a refrigerated location (F); one category; two products, one ambient and one 2–8 °C (E).
- [ ] W.3 Supplier: procurement creates it, QA reviews and approves it (G).
- [ ] W.4 PO: procurement creates and submits; manager approves (H).
- [ ] W.5 Receiving: warehouse receives both lines; QA inspects Passed and accepts with batch details (I).
- [ ] W.6 Release: the **owner** releases both batches with e-signatures (QA inspected, so QA cannot) (J).
- [ ] W.7 Stock: FEFO check, issue, return through movement history, small count, large count approved by the manager, transfer approved and completed (K, L).
- [ ] W.8 Cold chain: register a sensor on the refrigerated location; send a normal and an out-of-range reading with curl; investigate, resolve and close the excursion with two different people (N).
- [ ] W.9 Compliance: raise, assign, resolve and close an incident with two different people (O).
- [ ] W.10 Reports: export the inventory report and open it (R).
- [ ] W.11 Audit: verify the hash chain; everything above is in the trail with the right user names (P).
- [ ] W.12 Isolation: nothing from Meridian Biologics (Demo) is visible anywhere in this organization, and vice versa.

---

## X. Security behaviour

- [ ] X.1 **No token in the browser.** Developer tools → Application → Cookies: `pt_access` and `pt_refresh` are **HttpOnly**. Local storage and session storage hold no token. Console: `document.cookie` does not show them.
- [ ] X.2 **API still enforces permissions.** As **auditor@**, open http://localhost:3001/api/backend/api/v1/users → 403. As **warehouse@**, open http://localhost:3001/admin/users directly → the page shows an access error or empty state, never real user data.
- [ ] X.3 **Proxy is narrow.** http://localhost:3001/api/backend/metrics → `404 NOT_FOUND`; only `/api/v1/*` is forwarded.
- [ ] X.4 **Tenant isolation.** Copy a batch ID from the demo org, sign in to your Northwind org, open `/batches/<that id>` → "not found", not the batch.
- [ ] X.5 **Session renewal.** Leave the console open for more than 15 minutes (the access-token lifetime, `ACCESS_TOKEN_EXPIRE_MINUTES` in `backend/.env`), then click around → you stay signed in (the token is renewed silently).
- [ ] X.6 **Signed out everywhere** (V.5) and **deactivated user** (T.1.5) both end other sessions.
- [ ] X.7 **Security headers.** Developer tools → Network → any page → response headers include `X-Frame-Options: DENY` and `X-Content-Type-Options: nosniff`.

---

## Y. Errors, empty states, mobile and accessibility

- [ ] Y.1 http://localhost:3001/does-not-exist → the 404 page with a link back to the dashboard.
- [ ] Y.2 **Backend down:** `./start.sh stop` while signed in → the next action shows a readable error (toast or error panel with retry), not a white screen. `./start.sh -d` → retry works.
- [ ] Y.3 Empty states: the Northwind org (before W) shows friendly "No …" messages with a hint on every list page.
- [ ] Y.4 **Mobile width** (DevTools device toolbar, 375 px): sidebar hidden, **Open menu** button shows it, **Close menu** hides it; tables scroll sideways; dialogs fit the screen.
- [ ] Y.5 **Keyboard:** press Tab on a fresh page → "Skip to content" appears first. Dialogs: Tab stays inside, Esc closes. Every button and menu works without a mouse.
- [ ] Y.6 Loading states: lists show grey placeholder rows while loading; buttons show a spinner while saving and cannot be double-clicked.
- [ ] Y.7 **Double submit:** click Issue or Approve twice quickly → only one movement / decision is recorded (check Movement history or the audit trail).
- [ ] Y.8 Zoom the browser to 200 % → pages remain usable.

---

## Z. Wrap-up

- [ ] Z.1 Audit trail → **Verify hash chain** still reports "Chain intact" in both organizations after everything you did.
- [ ] Z.2 System health: Pending near 0, Dead-lettered 0 (or explained).
- [ ] Z.3 Logs: `backend/logs/backend.log` and the frontend log have no unexpected errors (`grep -i error`).
- [ ] Z.4 Every unticked box is in the Issue log below.

Want a fresh demo to repeat the run? `.venv/bin/python scripts/seed_demo.py --org-suffix 2` creates a
second, untouched demo organization (`owner@meridian2.example.com`, same password).

---

## Issue log

| # | Step | What happened | Expected | Screenshot / log line |
|---|---|---|---|---|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
