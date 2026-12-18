# PharmaTrace – Web Console Test Guide

A hands-on test of everything the web console does, screen by screen and role by role.

**How to use this guide**

1. Read **Part 1** once. It explains what PharmaTrace is for and, most importantly, *why* a button is
   sometimes missing, greyed out or refused. Most "is this a bug?" questions are answered there.
2. Do the **15-minute walkthrough** in **Part 2**. It follows one medicine from order to dispatch and
   shows how the pages connect.
3. Work through sections **A–Z**. Each section starts with *what the page is for* and *what you need
   before you start*, so you can do any section on its own, in any order.
4. Keep the **progress tracker** (Part 3) up to date: **Passed**, **Retest** or **Not started**.
   When something does not match, add it to the **Issue log** at the end.

The API-level checks are in `MANUAL_TEST_GUIDE.md`. This guide tests the same platform the way a
person uses it. You only need a terminal for the few steps marked **(terminal)**.

---

## Contents

- [Part 0. Before you start](#part-0-before-you-start)
- [Part 1. How PharmaTrace works](#part-1-how-pharmatrace-works)
- [Part 2. 15-minute walkthrough: one medicine from order to dispatch](#part-2-15-minute-walkthrough-one-medicine-from-order-to-dispatch)
- [Part 3. Progress tracker](#part-3-progress-tracker)
- [A. Sign-in, registration and passwords](#a-sign-in-registration-and-passwords)
- [B. Layout, navigation and look](#b-layout-navigation-and-look)
- [C. Role-based menus](#c-role-based-menus)
- [D. Dashboard](#d-dashboard)
- [E. Products and categories](#e-products-and-categories)
- [F. Warehouses and storage locations](#f-warehouses-and-storage-locations)
- [G. Suppliers and qualification](#g-suppliers-and-qualification)
- [H. Purchase orders](#h-purchase-orders)
- [I. Receiving and QA inspection](#i-receiving-and-qa-inspection)
- [J. Batches, release and electronic signatures](#j-batches-release-and-electronic-signatures)
- [K. Inventory, FEFO and stock movements](#k-inventory-fefo-and-stock-movements)
- [L. Transfers and stock counts](#l-transfers-and-stock-counts)
- [M. Approvals](#m-approvals)
- [N. Cold chain](#n-cold-chain)
- [O. Compliance incidents and rules](#o-compliance-incidents-and-rules)
- [P. Audit trail](#p-audit-trail)
- [Q. Notifications and email](#q-notifications-and-email)
- [R. Reports and exports](#r-reports-and-exports)
- [S. System health](#s-system-health)
- [T. Users and roles](#t-users-and-roles)
- [U. API keys](#u-api-keys)
- [V. Account settings and sessions](#v-account-settings-and-sessions)
- [W. Full lifecycle in a brand-new organization](#w-full-lifecycle-in-a-brand-new-organization)
- [X. Security behaviour](#x-security-behaviour)
- [Y. Errors, empty states, phones and keyboard](#y-errors-empty-states-phones-and-keyboard)
- [Z. Wrap-up](#z-wrap-up)
- [Issue log](#issue-log)

---

## Part 0. Before you start

### 0.1 Start the system

Terminal 1, backend:
```bash
cd ~/pharmatrace/backend
./start.sh                      # or ./start.sh -d to run it in the background
```
Terminal 2, web console:
```bash
cd ~/pharmatrace/frontend
npm run preview                 # builds once (a few minutes), then every page is fast
```
`npm run dev` also works, but it builds each page the first time you open it, so first visits take
several seconds. That slowness is the development server, not the app.

- [ ] 0.1.1 `./start.sh` ends with `backend ready: API http://localhost:8000/api/v1/docs`.
- [ ] 0.1.2 http://localhost:3001 opens the sign-in page.

### 0.2 Use a fresh demo organization

The demo organization **Meridian Biologics** holds records in every state (an approved purchase
order, a quarantined batch, an open excursion and so on), so every screen has something to show.

Testing changes those records: once you cancel the approved demo purchase order, it is no longer
there to cancel. For a full run, create a fresh copy of the demo first:
```bash
cd ~/pharmatrace/backend && .venv/bin/python scripts/seed_demo.py --org-suffix 2
```
This creates **Meridian Biologics 2**. Its logins are the ones below with `meridian2` instead of
`meridian` (for example `owner@meridian2.example.com`), with the same password. Use a new suffix
(3, 4, …) whenever you want a clean start. Record names in this guide refer to a fresh organization.

In a copy, the demo record numbers carry the same suffix: `ADA24D05` is `ADA24D05-2`, `PO-24002` is
`PO-24002-2`, receipts are `GRN-2-2612-…`. Searching for the number without the suffix still finds it.

### 0.3 Accounts

Password for every demo account: **`PharmaDemo2026!`**

| Login | Person | Role | What they mostly do |
|---|---|---|---|
| `owner@meridian.example.com` | Olivia Carter | Owner | everything, including users, API keys, system health |
| `admin@meridian.example.com` | Grace Okafor | Admin | everything; used here to release batches |
| `manager@meridian.example.com` | Thomas Brennan | Manager | approves purchase orders, transfers, count corrections |
| `procurement@meridian.example.com` | Daniel Mensah | Procurement officer | suppliers and purchase orders |
| `warehouse@meridian.example.com` | Sofia Reyes | Warehouse staff | receiving deliveries, issuing, transfers, sensors |
| `warehouse2@meridian.example.com` | Liam O'Brien | Warehouse staff | a second warehouse person |
| `inventory@meridian.example.com` | Marcus Lindqvist | Inventory manager | stock counts, write-offs, approving corrections |
| `qa@meridian.example.com` | Hannah Fischer | QA officer | inspections, quarantine, supplier approval, release |
| `compliance@meridian.example.com` | Amara Nwosu | Compliance officer | incidents, rules, excursions, recalls |
| `lab@meridian.example.com` | Yuki Tanaka | Lab technician | takes QC samples from stock |
| `auditor@meridian.example.com` | Elena Rossi | Viewer | read-only |
| `former.employee@meridian.example.com` | Victor Hale | (deactivated) | must not be able to sign in |

### 0.4 Two people at once

Many actions need a **second person** (see Part 1.3). Use two browsers, or a normal and a private
window, so two people are signed in at the same time. Each private window is a separate session.

### 0.5 Helpful side tools

| Tool | Address | Use |
|---|---|---|
| Mailpit | http://localhost:8026 | every email the platform sends |
| MinIO console | http://localhost:9001 (`minioadmin` / `minioadmin_secure`) | stored certificates and export files |
| Backend log | `backend/logs/backend.log` | what the API and background workers did |
| Frontend log | `frontend/logs/dev.log` or `frontend/logs/preview.log` | what the web server did |

---

## Part 1. How PharmaTrace works

### 1.1 What the system is for

PharmaTrace tracks medicines through a pharmaceutical warehouse and proves, for every unit, that it
was bought from a qualified supplier, checked on arrival, released by an authorised person, stored
at the right temperature and handled by named people. Regulators (FDA 21 CFR Part 11, EU GMP Annex 11)
require that proof.

A medicine's journey, and the page where each step happens:

```
Supplier qualified ─► Purchase order ─► Delivery received ─► QA inspection ─► Batch released ─► Stock
  (Suppliers)        (Purchase orders)    (Receiving)         (Receiving)       (Batches)      (Inventory)
                                                                                                  │
          Issue to a customer or lab, move between sites, count and correct, write off  ◄────────┘
                     (Inventory, Transfers & counts, Approvals)

Running alongside the whole time:
  Cold chain   sensors watch every storage location; out-of-range readings open "excursions"
               and can automatically quarantine the batches stored there
  Compliance   quality incidents, and the rules that set the system's limits
  Audit trail  a tamper-evident record of every change, with who did it and when
```

| Page | What it is for | Who mostly uses it |
|---|---|---|
| Dashboard | What needs attention today | everyone |
| Inventory | How much of each batch is where; issuing, moving, counting and writing off stock | warehouse, inventory manager |
| Batches | Each received batch: its expiry, quality status, release decision and history | QA |
| Receiving | Deliveries that arrived against a purchase order, waiting for QA to inspect and accept | warehouse, QA |
| Transfers & counts | Moving stock between locations, and corrections found by stock counts | warehouse, inventory manager |
| Purchase orders | Ordering from suppliers; drafting, approving, receiving | procurement, manager |
| Suppliers | Who you may buy from and whether they are approved | procurement, QA |
| Approvals | Everything waiting for a second person's decision, in one list | manager, QA |
| Cold chain | Temperature readings, out-of-range events (excursions) and the sensors | warehouse, compliance |
| Compliance | Quality incidents from report to closure, and the rules that set the system's limits | compliance, QA |
| Audit trail | Every change ever made, and a check that nobody altered the record | QA, auditors |
| Products, Warehouses | Master data: what you stock and where it can be stored | inventory manager |
| Reports | Ready-made reports and Excel/CSV exports | managers |
| System health | Whether events reach connected systems | administrators |
| Users & roles, API keys | Who can sign in, what each role may do, and system-to-system access | owner, admin |

### 1.2 Why a button is missing, greyed out or refused

There are four reasons, and each one looks different on screen.

| What you see | Why | Example |
|---|---|---|
| **The menu item or button is not there at all** | Your **role** does not have that permission. The page only offers what you are allowed to do. | Procurement has no **Batches** menu. The Viewer sees no **New …** buttons. Warehouse staff see no **Inspect** button on a delivery. |
| **The button is not there for this record** | The record is in a **status** where that action makes no sense. | **Receive goods** appears only after a purchase order is approved. **Cancel PO** disappears once goods have arrived. **Release** appears only on a batch that is waiting for release. |
| **The button is there but greyed out**, or the action is **refused** with a message about another person | **Separation of duties**: a second person must do or check this step (see 1.3). | You created a purchase order, so you cannot approve it yourself. |
| **The action is refused with a message** | A **business rule** about the data. The message says what to do instead. | Deactivating a product that still has stock; receiving more than was ordered; accepting an already-expired batch. |

When a status hides a button, Part 1.4 lists which buttons each status offers.

### 1.3 Separation of duties (the "second person" rules)

Pharmaceutical rules require that no single person can complete a critical process alone.

| Rule | What happens if you try |
|---|---|
| The author of a purchase order cannot approve or reject it | **Approve** and **Reject** are greyed out, with the hint "You created this PO: another person must approve it" |
| The person who logged a delivery cannot inspect, accept or reject it | refused with a message |
| The person who inspected a delivery cannot release the resulting batch | refused with a message |
| The requester of a transfer or count correction cannot approve it | the buttons are greyed out for them |
| The person who resolved an incident or excursion cannot close it | refused: someone else must verify and close it |

Separation of duties only shows up for people who have *both* permissions. The owner and admin can
do everything, so they are the easiest way to see these rules in action.

### 1.4 Which buttons each status offers

**Purchase order**

| Status | Buttons (for people with the right role) |
|---|---|
| Draft | Submit, Cancel PO, Delete draft; lines can be added and removed |
| Pending approval | Approve, Reject (by someone other than the author), Cancel PO |
| Approved | Receive goods, Cancel PO |
| Partially received | Receive goods only (goods have arrived, so it can no longer be cancelled) |
| Received, Rejected, Cancelled | none (finished) |

**Delivery (goods receipt)**

| Status | Buttons |
|---|---|
| Pending | Inspect, Reject |
| Inspected (passed or conditional) | Accept, Reject |
| Accepted, Partially accepted, Rejected | none (finished) |

**Batch**

| Quality status | Buttons |
|---|---|
| Pending (waiting for release) | Release (with electronic signature), Quarantine, Reject |
| Approved (released) | Quarantine, Recall |
| Quarantined | Lift hold (returns it to Pending, so it must be released again), Reject, Recall |
| Recalled, Rejected, Expired | none (permanent) |

### 1.5 Electronic signatures

Releasing a batch and writing off stock need your password again. This is an **electronic
signature** under 21 CFR Part 11: it records who signed, what the signature means (for example
"Final release"), when, and why. A wrong password is refused and the failed attempt is recorded.

---

## Part 2. 15-minute walkthrough: one medicine from order to dispatch

You will order 100 doses of the Spikevax mRNA vaccine, receive them, check them, release them and
send 10 out, signing in as six different people. Use two windows (Part 0.4). Replace `1204` below
with today's date (month and day) so the numbers are new each time.

- [ ] **2.1 Order** (`procurement@`). **Purchase orders → New purchase order.** Supplier *Helix
  Vaccines GmbH*, PO number `PO-WALK-1204`, expected delivery next week, one line: *Spikevax mRNA
  COVID-19 Vaccine*, 100 units at 19.50. **Create draft**, then **Submit**.
  → Status *Pending approval*. Daniel cannot approve his own order.
- [ ] **2.2 Approve** (`manager@`, second window). Open `PO-WALK-1204` → **Approve** with a short
  comment. → Status *Approved*. **Receive goods** now appears for warehouse staff.
- [ ] **2.3 Receive** (`warehouse@`). Open the order → **Receive goods**: warehouse *WH-RTP*,
  receipt number (a suggestion such as `GRN-PO-WALK-1204-1204` is filled in; keep it or type
  `GRN-WALK-1204`), location *U-ULT-02*. **Received qty** is already filled with the 100 still
  outstanding; check it still says 100 → **Log receipt**.
  → The order is *Received*; the delivery waits on **Receiving** with status *Pending*.
- [ ] **2.4 Inspect** (`qa@`). **Receiving** → open `GRN-WALK-1204` → **Inspect** → result
  *Passed*, a short observation → **Record result**. → Status *Inspected*.
- [ ] **2.5 Accept** (`qa@`). **Accept** → batch number `MRV-WALK-1204`, lot number
  `LOT-WALK-1204`, manufacturing date last month, expiry date next year, accept all 100.
  → Status *Accepted*. A new batch exists, but nobody may use it until it is released.
- [ ] **2.6 Release** (`admin@`). **Batches** → `MRV-WALK-1204` → **Release** → release notes and
  your password → sign. → *Approved / Released*. (Hannah inspected it, so she may not release it.)
- [ ] **2.7 Dispatch** (`warehouse@`). **Inventory** → find the `MRV-WALK-1204` row → **…** →
  **Issue stock**: 10 units, purpose *Dispatch* → **Issue**. → On hand and Available for that row both go from 100 to 90 (they are equal because
  the batch is released and nothing is reserved).
- [ ] **2.8 Prove it** (`owner@`). Open the batch → **Traceability** shows supplier, delivery,
  inspection and current location; **Signatures** shows Grace's release. **Audit trail** (newest
  first) → the steps above appear at the top with each person's name. Type `release` in the
  **Action** box → Grace's release of your batch is listed. Click a batch entry → "Show this
  entity's full history" for that batch alone.
  **Verify hash chain** → *Chain intact*.

You have now used Purchase orders, Approvals rules, Receiving, Batches, Inventory and the Audit trail
in the same order the real process uses them.

---

## Part 3. Progress tracker

Statuses come from your test runs. **Retest** marks steps that changed after you tested them (a
fixed bug or a rewritten step); **Not started** steps have not been done yet.

| Section | Status | Notes |
|---|---|---|
| Part 2 walkthrough, A.1–A.4 | Passed | |
| A.5.1–A.5.4 | Passed | |
| A.5.5–A.5.7 | Passed | by `./scripts/password_reset_checks.sh` (12 passed) |
| B, C, D, E, F, H, I, K, P, Q, R, S, U | Passed | |
| E.5, F.9–F.11, G.1–G.5 | Passed | |
| J | Passed | |
| L | Passed | |
| M | Passed | M.10 not needed: the last request was decided in M.9 |
| N.1.0–N.1.3, N.2, N.3 | Passed | |
| N.1.4–N.1.5 | Passed | |
| N.1.6 | Passed | |
| O | Passed | |
| T | Passed | |
| V | Passed | |
| W | Passed | |
| X.1 | Passed | |
| X | Passed | `./scripts/security_checks.sh`: 18 passed |
| Y | Passed | |
| Z.1–Z.3 | Passed | |
| Z.4 | Passed | every section passed; nothing open in the issue log |

---

## A. Sign-in, registration and passwords

**What this is for:** getting into the console, creating a new customer organization, and
recovering a forgotten password.
**Before you start:** be signed out.

### A.1 Sign in and out
- [ ] A.1.1 Open http://localhost:3001 → you are sent to the sign-in page.
- [ ] A.1.2 Click **Sign in** with both fields empty → "Enter a valid email address" and "Password is required".
- [ ] A.1.3 Type a password and click the **eye** icon → it becomes readable; click again → hidden.
- [ ] A.1.4 Sign in as `owner@` with a wrong password → "Email or password is incorrect." shown in red **just above the Sign in button**.
- [ ] A.1.5 Correct password → the dashboard, greeted "Good morning / afternoon / evening, Olivia".
- [ ] A.1.6 The top bar shows **Meridian Biologics** only (no "(Demo)", no licence number). The account menu (initials **OC**) shows the email. **Sign out** → back on the sign-in page.
- [ ] A.1.7 Press the browser **Back** button → you stay on the sign-in page, not the dashboard.
- [ ] A.1.8 While signed in, open http://localhost:3001/login → you are sent to the dashboard.

### A.2 Deep link after sign-in
- [ ] A.2.1 Signed out, open http://localhost:3001/batches?quality_status=QUARANTINED → you are sent to sign in.
- [ ] A.2.2 Sign in → you land on Batches with the Quarantined filter set, not on the dashboard.

### A.3 Refused sign-ins
- [ ] A.3.1 `former.employee@` → "This account is deactivated. Contact your administrator."
- [ ] A.3.2 **Lockout.** `warehouse2@` with a wrong password 5 times → "Too many failed attempts. This account is temporarily locked." The correct password is also refused for 15 minutes.
- [ ] A.3.3 **Rate limit.** More than 10 sign-in attempts within a minute → "Too many sign-in attempts from this network. Wait a minute and try again." (A.3.2 may trigger this already; wait a minute before continuing.)

### A.4 Register a new organization
- [ ] A.4.1 On the sign-in page, under "New to PharmaTrace?", click **Create an organization account**.
- [ ] A.4.2 Submit the empty form → each field shows its own message, and fields in the same row stay aligned.
- [ ] A.4.3 Mismatched passwords → "Passwords do not match". Under 12 characters → "At least 12 characters".
- [ ] A.4.4 Register **Northwind Pharma Test** with a test email (any address; mail goes to Mailpit) → you are signed in as its owner on an empty dashboard.
- [ ] A.4.5 Sign out and register again with the **same email** → refused under the email field: "An account with this email address already exists. Sign in or reset your password instead." No second account is created.

Keep this organization: section **W** uses it.

### A.5 Forgot and reset password
**Before you start:** the email address from A.4.4 (or any account whose email you can see in Mailpit).
- [ ] A.5.1 Signed out → **Forgot password?** → enter the email → a message that an email is on its way.
- [ ] A.5.2 Do the same with an email that does not exist → the **same** message (the page never reveals which emails have accounts).
- [ ] A.5.3 Mailpit → "Reset your PharmaTrace password" → the link opens the "Choose a new password" page.
- [ ] A.5.4 Mismatched passwords → "Passwords do not match." Under 12 characters → "Use at least 12 characters."
**Script for A.5.5–A.5.7:** `cd ~/pharmatrace/backend && ./scripts/password_reset_checks.sh` (needs the worker and Mailpit running) checks all three and ends with "0 failed".

- [ ] A.5.5 A valid new password → you are sent to sign in with "Password updated. Sign in with your new password." Sign in with it.
- [ ] A.5.6 Open the same email link again → the page says "This reset link has already been used or has expired. Each link works once." with **Request a new link**; no password form is shown.
- [ ] A.5.7 If another browser was signed in as this user before the reset, its next click sends it to the sign-in page (every session ends when the password changes).

Changing your password from Settings is in section **V**.

---

## B. Layout, navigation and look

**What this is for:** finding your way around.
**Before you start:** sign in as `owner@`.

- [ ] B.1 The sidebar groups: Overview, Operations, Procurement, Quality & compliance, Master data, Insights, Administration.
- [ ] B.2 The current page is highlighted, including on detail pages (a batch page keeps **Batches** highlighted).
- [ ] B.3 Every sidebar link opens its page without an error.
- [ ] B.4 The theme button (sun / moon / monitor) cycles light → dark → system. Dashboard charts, tables and dialogs stay readable in dark mode.
- [ ] B.5 Reload → the chosen theme is remembered.
- [ ] B.6 Every page has a title and a one-line description in plain English.
- [ ] B.7 Status badges use sentence case ("Pending approval", "Refrigerated (2–8 °C)") and colour: green good, amber needs attention, red blocked.
- [ ] B.8 In every form, required fields have a red asterisk after the label (for example **New product**: SKU, Name, Dosage form, Storage condition). Optional fields have none.

---

## C. Role-based menus

**What this is for:** checking that each person only sees what their job needs. The server
enforces the same rules (section **X** proves it); the menu just hides what you could not use.
**Before you start:** nothing; sign in as each user in turn.

| Role (login) | Must see | Must **not** see |
|---|---|---|
| Owner, Admin | all 16 items | – |
| Manager | everything except System health and API keys | System health, API keys |
| Inventory manager, QA officer, Compliance officer | everything except the three on the right | System health, Users & roles, API keys |
| Viewer (`auditor@`) | Dashboard, Inventory, Batches, Receiving, Transfers & counts, Purchase orders, Suppliers, Approvals, Cold chain, Compliance, Products, Warehouses, Reports | Audit trail, System health, Users & roles, API keys |
| Warehouse staff | Dashboard, Inventory, Batches, Receiving, Transfers & counts, Purchase orders, Approvals, Cold chain, Products, Warehouses | Suppliers, Compliance, Audit trail, Reports, System health, admin pages |
| Procurement officer | Dashboard, Inventory, Receiving, Transfers & counts, Purchase orders, Suppliers, Approvals, Products, Warehouses, Reports | Batches, Cold chain, Compliance, Audit trail, System health, admin pages |
| Lab technician | Dashboard, Inventory, Batches, Transfers & counts, Cold chain, Products | everything else |

- [ ] C.1 Owner  - [ ] C.2 Admin  - [ ] C.3 Manager  - [ ] C.4 Inventory manager  - [ ] C.5 QA officer
- [ ] C.6 Compliance officer  - [ ] C.7 Viewer  - [ ] C.8 Warehouse staff  - [ ] C.9 Procurement officer  - [ ] C.10 Lab technician
- [ ] C.11 For each role the dashboard opens without an error (groups the role cannot read are simply not shown).
- [ ] C.12 As `auditor@` (Viewer): no **New product**, **New purchase order**, **New supplier** or **Raise incident** buttons; the Inventory row menu only offers **Movement history**; batch pages show no Release, Quarantine or Recall buttons.

---

## D. Dashboard

**What this is for:** what needs attention today, at a glance. Every tile links to the list behind it.
**Before you start:** sign in as `owner@` in the demo organization.

- [ ] D.1 Three groups of tiles: **Stock and batches** (Units on hand, Expiring within 30 days, Expired, still in stock, In quarantine), **Quality and cold chain** (Open incidents, Open excursions, Approvals waiting) and **Procurement** (Open purchase orders, Approved suppliers). Tiles in a row are the same height.
- [ ] D.2 Look at the small icon square on each problem tile (Expiring, Expired, In quarantine, Open incidents, Open excursions, Approvals waiting): it is amber or red when the number is above 0 and grey when it is 0. To see a change, resolve the last open item of one kind (or use your empty Northwind organization, where every tile is grey).
- [ ] D.2a Charts use one teal for stock, burnt orange for quarantined stock and red only for the *Expired* bar. Legend text stays grey.
- [ ] D.3 Click each tile → the matching list opens already filtered, and its count matches the tile (for example **In quarantine** → Batches filtered to Quarantined; **Open incidents** → Compliance filtered to *Open or assigned*; **Open excursions** → Cold chain filtered to *Open or investigating*).
- [ ] D.4 **Stock by time to expiry**: each bar shows its number above it, even small ones; hovering shows the full label, such as "8–30 days".
- [ ] D.5 **Stock by warehouse**: WH-BOS, WH-DUB and WH-RTP, with a legend (On hand / Quarantined) and the quarantined part in red.
- [ ] D.6 **Open temperature excursions** names the location (for example "WH-DUB / C-REF-02"), the temperature and the allowed range, with a severity badge. **View all** opens Cold chain.
- [ ] D.7 **Waiting for your decision** lists requests you may decide. **View all** opens Approvals.
- [ ] D.8 Do something elsewhere (for example approve a request in **M**), come back → the numbers change.
- [ ] D.9 Narrow the window to phone width → tiles sit two per row and the chart labels do not overlap.
- [ ] D.10 In your empty organization (A.4.4) the dashboard shows friendly messages ("No warehouses yet", "Every location is within range", "Nothing to approve"), not errors.

---

## E. Products and categories

**What this is for:** the list of medicines you stock, with their identifiers and storage needs.
Other pages (orders, batches, inventory) pick products from here.
**Before you start:** sign in as `owner@`. Open **Products**.

### E.1 Browse
- [ ] E.1.1 11 demo products with SKU, name, dosage form, category and storage condition (for example "2 to 8 °C").
- [ ] E.1.2 Search "insulin" → the insulin product only. Search `SKU-ADA-40` → adalimumab. The **×** in the search box empties it.
- [ ] E.1.3 Filter category *Vaccines* → the two vaccines; storage condition *Frozen* or *Ultra-low* → matching products. **Clear filters** appears as soon as a filter is set and resets them all.
- [ ] E.1.4 The status filter reads *Active products / Inactive products / All products*.

### E.2 Create
- [ ] E.2.1 **New product** → submit empty → a message under each required field.
- [ ] E.2.2 Create `SKU-TEST-<date>` "Test Vaccine 10 mcg", dosage form Vial, category Vaccines, storage Refrigerated, minimum 2 °C, maximum 8 °C, reorder level 50 → it appears in the list.
- [ ] E.2.3 Minimum temperature higher than maximum → refused with a plain-English message saying which field is wrong.
- [ ] E.2.4 An SKU that already exists → refused; the form stays open with your data.
- [ ] E.2.5 Open **New product**, type in a field, then press **Esc** (or click outside, or the ×) → a small "Discard your changes?" dialog appears over the form. **Keep editing** keeps your text; **Discard** closes the form. Open **New product** again → it is empty and closes with Esc without asking.

### E.3 Edit, deactivate, reactivate
A product's actions are in the **…** menu at the end of its row.
- [ ] E.3.1 **Edit** your test product → SKU and dosage form are locked; change the name → saved.
- [ ] E.3.2 **Deactivate** it (it has no stock) → it moves to *Inactive products*.
- [ ] E.3.3 Set the filters to *Active products* and *All categories* (or press **Clear filters**), search "panadol", then **Deactivate** *Panadol 500 mg Tablets* (has stock) → the dialog stays open and shows, in red: "Panadol 500 mg Tablets still has N units in stock. Issue, transfer or write off the stock before deactivating it." (Search only looks inside the current filters, so a leftover *Inactive* filter hides it.)
- [ ] E.3.4 Filter *Inactive products* → **Reactivate** your test product → back under *Active products*.

### E.4 Categories tab
- [ ] E.4.1 Six demo categories. **New category** "Dermatology" → saved.
- [ ] E.4.2 Edit its description → saved. **Deactivate** it → inactive. **Reactivate** it → active again. (A product cannot be reactivated while its category is inactive.)
- [ ] E.4.3 As `warehouse@` (may read products, not change them): the lists show but no New / Edit / Deactivate buttons, and no row checkboxes.

### E.5 Delete unused products and categories
**Why it works this way:** GMP rules require that a record with history is kept, so only records
nothing refers to (no batches, stock, orders, deliveries or movements) can be deleted. Anything
else is kept and can only be deactivated. Every deletion is written to the audit trail.
- [ ] E.5.1 Create a product `SKU-DEL-<date>` (no stock). Row **…** → **Delete…** → the dialog says it is permanent → **Delete** → "… deleted"; the product is gone from every filter, including *All products*.
- [ ] E.5.2 Tick the checkboxes of *Adalimumab 40 mg* and *Amoxil 500 mg* → a bar shows "2 products selected" → **Delete** → **Delete**. Result: "Nothing deleted, 2 kept", and each is listed with the reason, for example "Has batches, stock records, purchase orders, deliveries and stock movements. Deactivate it instead: records with history must be kept." Both are still in the list.
- [ ] E.5.3 Mixed selection: create one more unused product, tick it together with *Amoxil* → **Delete** → "1 deleted, 1 kept"; only Amoxil is listed.
- [ ] E.5.4 The header checkbox ticks every row on the page; ticking again clears them. **Clear selection** clears the bar. Changing a filter drops rows that are no longer shown from the selection.
- [ ] E.5.5 **Categories** tab: tick the *Perf …* categories (left over from testing, no products) → **Delete** → all deleted. A category that still has products, such as *Vaccines*, is kept with "Has products."
- [ ] E.5.6 **Audit trail** → Action "deleted" → one entry per deleted record (for example `PRODUCT_DELETED`), showing who deleted it and the old values.

---

## F. Warehouses and storage locations

**What this is for:** your sites and the storage locations inside them. Every location has a
temperature zone, which tells the cold chain what range to expect.
**Before you start:** sign in as `owner@`. Open **Warehouses**.

- [ ] F.1 Three site cards: WH-BOS (Boston), WH-DUB (Dublin), WH-RTP (Research Triangle). Each shows "Site manager: Marcus Lindqvist", the number of locations and "Temperature-controlled".
- [ ] F.2 Click the WH-BOS card → its locations on the right, with zones in plain words: "Ambient (15–25 °C)", "Refrigerated (2–8 °C)", "Frozen (−20 °C)", and capacities. The address shows the full country name.
- [ ] F.3 **Location** → create `TEST-<date>`, zone T, shelf 01, bin 01, temperature zone Refrigerated, capacity 100 → saved.
- [ ] F.4 Create another location with the same code in the same warehouse → refused with a readable message (no codes or request numbers).
- [ ] F.5 **Edit** your location (change its name) → saved. **Deactivate** it → *Inactive*. **Reactivate** it → active again.
- [ ] F.6 **New warehouse** `WH-T<date>` "Test Site": the **Country** field is a list; choose *Germany* → saved; the card's address reads "Germany".
- [ ] F.7 Select your new site → **Deactivate** → it disappears from *Active*. The status filter (*Active / Inactive / All*) shows it under *Inactive*, where **Reactivate** brings it back.
- [ ] F.8 **Deactivate** WH-BOS (holds stock) → refused: "Warehouse still holds stock; transfer it out first."
- [ ] F.9 Create a location `DEL-<date>` in WH-BOS → row **…** → **Delete…** → deleted. (Location actions are in the **…** menu.)
- [ ] F.10 Tick two WH-BOS locations that hold stock → **Delete** → both kept, each with the reason (stock records, stock movements, temperature readings and so on).
- [ ] F.11 Create a warehouse `WH-DEL<date>` with one location → select its card → **Delete** → the warehouse and its location are deleted. On WH-BOS, **Delete** → kept, with the reason.

---

## G. Suppliers and qualification

**What this is for:** the approved supplier list. Before you may buy from a supplier, QA must
qualify (approve) them. Suspending a supplier stops new orders without deleting anything.
**Before you start:** for G.1 sign in as `owner@`; other steps name the person to use.

### G.1 Browse
- [ ] G.1.1 Eight suppliers. Qualification: **Approved** for five (Andes, CryoCell, Coastal, Helix, Northbridge), *Under review* (Baltic), *Pending* (Pacific), *Rejected* (Rapid). Status: Coastal is **Suspended**, the rest *Active*. So five are approved, but only four (approved **and** active) can receive new orders. Countries show full names (for example "Lithuania").
- [ ] G.1.2 Search "SUP-BLT" → Baltic only. Qualification *Rejected* → Rapid only. Status *Suspended* → Coastal only. **Clear filters** resets.

### G.2 Create (`procurement@`)
- [ ] G.2.1 **New supplier** `SUP-T<date>` "Test Supplies Ltd", country chosen from the list → "Supplier SUP-T… created; pending qualification".
- [ ] G.2.2 The same supplier code again → refused.

### G.3 Qualification (`qa@`)
**Before you start:** a *Pending* supplier, such as the one from G.2.
- [ ] G.3.1 Row menu → **Start review** (optional comment) → *Under review*.
- [ ] G.3.2 On the supplier now *Under review*: **Approve** with an evidence comment → *Approved*; the message says purchase orders can now be raised.
- [ ] G.3.3 On Pacific (pending): **Reject** → *Rejected*. **Start review** is offered again on the rejected supplier → *Under review* (a rejected supplier can be re-assessed).
- [ ] G.3.4 As `procurement@`: Start review, Approve and Reject are not offered (procurement may not qualify suppliers).
- [ ] G.3.5 The row menu only offers what fits the supplier's state: *Pending* → Start review, Reject; *Under review* → Approve, Reject; *Approved* and active → Suspend; *Rejected* → Start review. Approving straight from *Pending* is not possible: qualification is a review.

### G.4 Suspension and deactivation
**Before you start:** an approved, active supplier with no orders, such as the one from G.2–G.3.
- [ ] G.4.1 As `qa@` or `compliance@`: **Suspend** it with a reason → *Suspended*; the message says no new purchase orders until reactivated.
- [ ] G.4.2 As `procurement@`: **New purchase order** → open the supplier list → the suspended supplier **is not in the list**. That is how the suspension takes effect.
- [ ] G.4.3 Back as `qa@`: **Reactivate** with a reason → *Active*; it appears in the purchase order supplier list again.
- [ ] G.4.4 As `procurement@`: **Deactivate** the same supplier with a reason → it leaves the Active list (filter *Inactive* to see it). Deactivating keeps its history; nothing is deleted.

### G.5 Delete unused suppliers (`procurement@`)
- [ ] G.5.1 Create a supplier `SUP-DEL-<date>` → row menu → **Delete…** → deleted.
- [ ] G.5.2 Tick *Andes* and your new test supplier from G.2 (if it has no purchase orders) → **Delete** → the unused one is deleted; Andes is kept with "Has purchase orders and batches."
- [ ] G.5.3 As `qa@` (may qualify, not manage, suppliers): no checkboxes and no **Delete…**.

---

## H. Purchase orders

**What this is for:** ordering from qualified suppliers. An order is drafted, submitted, approved by
a second person, then received at the warehouse (see the status table in Part 1.4).
**Before you start:** each sub-section names the people to use. Use a PO number nobody has used,
for example `PO-T<date>-1`.

### H.1 Browse (`owner@`)
- [ ] H.1.1 Statuses visible: Draft, Pending approval, Approved, Partially received, Received, Rejected, Cancelled.
- [ ] H.1.2 Filter by status and by supplier; **Clear filters** resets.
- [ ] H.1.3 Open `PO-24001` → title "Purchase order PO-24001", the supplier name underneath, lines with product name and SKU, a summary with totals and **Deliveries received**.

### H.2 Create and edit a draft (`procurement@`)
- [ ] H.2.1 **New purchase order** → the supplier list offers exactly **four** suppliers: Andes, CryoCell, Helix, Northbridge. The others are left out on purpose: Coastal is approved but suspended; Baltic, Pacific and Rapid are not approved (see G.1.1).
- [ ] H.2.2 Supplier Helix, your new PO number, expected delivery next week, **Add line** twice (Spikevax 100 at 19.50; Varicella 50 at 41) → **Create draft**.
- [ ] H.2.3 The same PO number again → refused ("already exists").
- [ ] H.2.4 On the draft: add a third line, then remove it (bin icon). Removing the very last line is refused.
- [ ] H.2.5 Create a second throwaway draft → **Delete draft** (bin icon at the top) → it is gone.

### H.3 Submit and approve
- [ ] H.3.1 `procurement@`: **Submit** your draft → *Pending approval*; lines can no longer be edited.
- [ ] H.3.2 **The author cannot approve.** Procurement officers cannot approve at all, so test this with someone who can: as `owner@`, create and submit a small purchase order of your own, then open it → **Approve** and **Reject** are **greyed out**, and a note under the title says "You created this purchase order, so another person must approve or reject it".
- [ ] H.3.3 As `manager@`: open the order from H.3.1 → **Approve** with a comment → *Approved*. **Receive goods** now appears for warehouse staff.
- [ ] H.3.4 As `manager@`: open the owner's order from H.3.2 → **Reject** with a comment → *Rejected*; no buttons remain.
- [ ] H.3.5 **Cancel before delivery.** As `procurement@`: on an approved order with nothing received (create, submit and have it approved if needed) → **Cancel PO** with a reason → *Cancelled*.
- [ ] H.3.6 **No cancelling once goods arrived.** Open `PO-24002` (*Partially received*) → there is **no Cancel PO button**, only **Receive goods**. That is correct: part of the order is already in stock.

### H.4 Receive goods (`warehouse@`)
**Before you start:** an **Approved** purchase order, such as the one from H.3.3. **Receive goods**
only appears on approved or partially received orders, and only for people who log deliveries
(warehouse staff, owner, admin). On a *Pending approval* order you will see Approve / Reject instead.
- [ ] H.4.1 Open the approved order → **Receive goods** → warehouse *WH-RTP*, receipt number `GRN-T<date>-1`, location *U-ULT-02* for Spikevax, quantity 100 (leave Varicella at 0) → **Log receipt** → the delivery is logged and waits for QA inspection; the order becomes *Partially received*.
- [ ] H.4.2 **Receive goods** again with Varicella 200 (only 50 were ordered) → refused: the delivery exceeds the ordered quantity.
- [ ] H.4.3 **Deliveries received** on the order lists your receipt with status *Pending*.

---

## I. Receiving and QA inspection

**What this is for:** every delivery is checked by QA before it can become usable stock. QA inspects
(packaging, paperwork, temperature log), then accepts the goods into stock as a new batch, or rejects them.
**Before you start:** see each sub-section.

### I.1 Browse (`owner@`)
- [ ] I.1.1 Deliveries in every status: Pending, Inspected, Accepted, Partially accepted, Rejected. Filter by status and warehouse.
- [ ] I.1.2 Open the *Partially accepted* amoxicillin delivery → 5,200 received, 5,000 accepted; inspection *Conditional* with notes.
- [ ] I.1.3 Open a *Rejected* delivery → the failed inspection or the rejection reason is shown.

### I.2 Who may inspect
- [ ] I.2.1 **Role:** as `warehouse@`, open any *Pending* delivery → no **Inspect**, **Accept** or **Reject** buttons. Warehouse staff log deliveries but may not judge their quality.
- [ ] I.2.2 **Second person:** the owner may both log and inspect deliveries, but not the same one. As `owner@`, log a small delivery on any approved order (H.4.1), then open it and **Inspect** → refused: the person who logged the goods cannot inspect them. (The Inspect dialog also says so.)

### I.3 Inspect and accept (`qa@`)
**Before you start:** a *Pending* delivery logged by someone else, such as the one from H.4.1 or
Part 2 step 2.3.
- [ ] I.3.1 Open it → **Inspect** → *Passed*, an observation → **Record result** → *Inspected*.
- [ ] I.3.2 **Accept** → batch number `MRV-T<date>`, lot `LOT-T<date>`, manufacturing date 3 months ago, **expiry date in the past** → refused: expired material cannot be accepted.
- [ ] I.3.3 Correct the expiry to next year; accept 95 of the 100 → *Partially accepted*; the 5 rejected units are recorded.
- [ ] I.3.4 **Batches** → the new batch shows *Pending* / *Unreleased*. It exists, but cannot be used until released (J.3).

### I.4 Fail or reject a delivery (`qa@`)
**What these mean:** a **Failed** inspection rejects the whole delivery (for example broken cold
chain or wrong product); **Reject** throws out a delivery at any point before acceptance, with a reason.
- [ ] I.4.1 Open a *Pending* delivery (the demo amoxicillin one in Dublin, or log a new one on any approved order as in H.4.1) → **Inspect** → *Failed (reject receipt)* with an observation → the delivery becomes *Rejected*; no batch or stock is created.
- [ ] I.4.2 Open the demo *Inspected* adalimumab delivery (100 units, conditional) → **Reject** with a reason → *Rejected*.

---

## J. Batches, release and electronic signatures

**What this is for:** a batch is one manufacturing lot of a product. This page shows its expiry,
quality status and release decision, where it is, what happened to it, and the temperatures it saw.
Only a released batch can be issued.
**Before you start:** see each sub-section.

### J.1 Browse (`owner@`)
- [ ] J.1.1 Quality status filter: Approved, Pending, Quarantined, Recalled, Rejected, Expired, each showing the matching demo batches. Each row shows the batch number with its lot number underneath, and the product name with its SKU.
- [ ] J.1.2 Release status *Released* / *Unreleased*. Search `INS24C` → the three insulin batches.
- [ ] J.1.3 Expiry filter *Expires within 30 days* → only batches whose expiry date is within 30 days of today (in a fresh demo, `INS24C07`). Nothing from 2027 or later.

### J.2 Batch detail (open `MRV24E15`)
- [ ] J.2.1 **Status** card: quality, release, manufactured, and expiry with "(in N days)". **Quantities** card: received, available, held in quarantine, then "Stock movements to date" (Received, Issued, …).
- [ ] J.2.2 **Certificate of Analysis**: *Issued*, "Locked against changes until …" (stored so it cannot be altered), its file fingerprint; **Open certificate (PDF)** opens the PDF.
- [ ] J.2.3 **Traceability**: origin (supplier name, delivery and purchase order, QA inspection) and **Where it is now**.
- [ ] J.2.4 **Signatures**: columns Signed, Meaning, Signer, Reason, Record hash. The release shows Grace Okafor and the release notes as the reason. Older demo rows may show "Not recorded".
- [ ] J.2.5 **Temperature**: the readings from the location holding this batch, proving it stayed in range; "No excursions" for this batch.
- [ ] J.2.6 Open `ADA24D05` → **Temperature** shows a chart of readings and the Dublin excursion that quarantined it; the status note mentions automatic cold-chain quarantine.
- [ ] J.2.7 Open `INS24C19` → **Signatures** lists release, quarantine, hold lifted, release again, in order.

### J.3 Release with an electronic signature
**Before you start:** a *Pending* batch that `qa@` accepted, such as the one from I.3 or Part 2
step 2.5 (or the demo batch `CART24G01`).
- [ ] J.3.1 As `qa@` (who inspected it) → **Release** → sign with the correct password → refused: the inspector may not release the same batch.
- [ ] J.3.2 As `admin@` → **Release** → the "Final batch release" dialog lets you pick the signature meaning (*Final release*) and asks for release notes and your password. (Use `admin@`, not `owner@`: whoever received the goods or inspected the batch may not release it. Trying anyway → "Separation of duties: you received the goods for this batch, so another person must sign its final release.")
- [ ] J.3.3 Wrong password → "Password incorrect. The failed attempt has been recorded in the audit trail."
- [ ] J.3.4 Correct password → *Approved* / *Released*. The certificate card shows "Being generated…" and then *Issued* after a few seconds (refresh).

### J.4 Quarantine, lift, recall, reject
**Before you start:** a released batch of your own (from J.3), so the demo batches stay intact.
- [ ] J.4.1 As `qa@`: **Quarantine** with a reason (at least 5 characters; shorter → "Give a reason of at least 5 characters.") → *Quarantined*; its stock moves to "held in quarantine".
- [ ] J.4.2 **Inventory** → its row menu offers no **Issue stock** (quarantined stock cannot be used).
- [ ] J.4.3 **Lift hold** → back to *Pending*; the dialog explains it must be released again. Release it again as `admin@`.
- [ ] J.4.4 As `compliance@`: **Recall** → a warning that this is permanent → *Recalled*; no further actions are offered.
- [ ] J.4.5 **Reject** the demo quarantined batch `CEF24H09` → *Rejected* (permanent).
- [ ] J.4.6 Each action above appears in that batch's **Signatures** tab with the person and reason.

---

## K. Inventory, FEFO and stock movements

**What this is for:** how much of each batch is in each location, and every way stock leaves or
changes: issuing, transfers, counts and write-offs. **FEFO** (first expired, first out) means you
always use the batch that expires soonest.
**Before you start:** sign in as the person named in each step. Open **Inventory**.

### K.1 Browse (`owner@`)
- [ ] K.1.1 Tiles: **Units on hand**; **Available to use** (QA-released, in date, not reserved); **Units in quarantine** (stock of *quarantined* batches only); **Products at or below reorder level** (usable stock at or below the product's reorder level). The last two link to filtered lists that add up to the tile: the quarantine rows' *On hand* totals the tile, and the reorder list holds exactly the products counted (a product with several locations has several rows; a product with no stock at all is named in a note above the table).
- [ ] K.1.2 Columns: **Available** is what can be issued now (released and in date); **Held** is the rest (pending QA, quarantined, rejected, recalled or expired). A quarantined row shows Available 0. Filters: warehouse, product, batch status (including *Rejected*), stock level. *WH-DUB* + *Quarantined* → the automatically quarantined `ADA24D05`. **Clear filters** resets.
- [ ] K.1.3 A combination with nothing in it → "No stock matches these filters".

### K.2 FEFO allocation
- [ ] K.2.1 **FEFO allocation** → Insulin Glargine, 500 → the plan takes the **earliest-expiring released** batch first, then the next. Quarantined and expired batches are never suggested.
- [ ] K.2.2 More than exists → "Shortfall" with the missing amount. A coverable amount → "Fully covered".
- [ ] K.2.3 A product with no usable stock (ceftriaxone) → "No issuable stock".

### K.3 Issue, history, return (`warehouse@`)
- [ ] K.3.1 Row menu (**…**) on `PCM24B11` → **Issue stock** → 100 units, purpose *Dispatch*, a reason → **Issue** → Available drops by 100.
- [ ] K.3.2 Issue more than is available → refused with a clear message.
- [ ] K.3.3 Row menu on the expired `IBU24L08`, the recalled `OND24J05` or any quarantined, rejected or pending batch → **Issue stock** is not in the menu.
- [ ] K.3.4 **Movement history** on `PCM24B11` → receipt, issues, write-off and adjustments, each with time and a **By** column naming the person.
- [ ] K.3.5 As `lab@`: issue 2 units of `MRV24E15` with purpose *QC sample* → works (lab technicians may take samples).

### K.4 Write-off (`inventory@`)
- [ ] K.4.1 **Write off…** on `PCM24B11` → 10 units, category Damage, a reason, your password → **Sign write-off** → recorded.
- [ ] K.4.2 Wrong password → refused; nothing is written off.
- [ ] K.4.3 As `warehouse@` the **Write off…** item is not in the menu (needs the inventory manager).

---

## L. Transfers and stock counts

**What this is for:** moving stock between locations, and correcting the system when a physical
count differs. Both need a second person's approval (large count differences only).
**Before you start:** see each sub-section. Open **Transfers & counts**.

### L.1 Stock counts (`warehouse@` records, `inventory@` decides)
- [ ] L.1.1 **Inventory** → row menu on an approved batch with plenty of stock (for example `INS24C19` at WH-DUB / C-REF-01, On hand 100) → **Record count**. In **Counted quantity** type the on-hand number **minus 5** (for 100, type **95**, not 5) → applied at once: *Completed*, and On hand becomes 95. The count is the number you physically counted, so the difference is On hand minus what you type; up to 10 units of difference needs no approval.
- [ ] L.1.2 Same row → **Record count** with **80** (15 fewer than 95) → "Variance above threshold: sent for second-person approval", status *Pending*. (The 10 comes from the *Large adjustment approval* rule; O.2.5 changes it.)
- [ ] L.1.3 **Transfers & counts → Count adjustments**: each row names the product, SKU, batch (a link) and location, and the person who requested it. Your request is *Pending* and shows "Waiting for another person to approve" (no buttons for you).
- [ ] L.1.4 As `inventory@` (or `manager@`): the same tab shows **Approve** and **×** (reject) on other people's pending counts. **Approve** one with a comment → *Completed*; the stock on hand changes to the counted amount. **×** another with a reason → *Rejected*, stock unchanged.
- [ ] L.1.5 Demo adjustments show *Completed*, *Pending* and *Rejected*.

### L.2 Transfers
- [ ] L.2.1 As `warehouse@`: **Inventory** → row menu on `VAR24F03` → **Transfer…** → destination Boston F-FRZ-02, quantity 10 → **Request transfer** → waiting for approval.
- [ ] L.2.2 Try to transfer a quarantined batch (`ADA24D05`) → refused: "Batch … is quarantined and cannot be transferred." (The *Block transfers of quarantined stock* rule does this; O.2.6 turns it off.)
- [ ] L.2.3 **Transfers** tab: each row shows the product name, SKU and **Batch** number, the from and to locations on two lines, and the requester's name. Your own *Pending* request shows "Waiting for another person to approve" instead of **Approve**.
- [ ] L.2.4 As `manager@`: **Approve** → *Approved*. As `warehouse@`: **Start** → *In transit*; **Complete** → stock moved; Inventory shows it at the new location.
- [ ] L.2.5 Demo transfers: the approved paracetamol transfer can be **Started**; the in-transit insulin transfer can be **Completed**; the pending mRNA transfer can be cancelled (**×**) with a reason.
- [ ] L.2.6 The status filter separates Pending, Approved, In transit, Completed, Cancelled.

---

## M. Approvals

**What this is for:** one list of everything waiting for a second person: purchase orders,
transfers and count corrections. Deciding here is the same as deciding on the record's own page.
**Where it is:** **Approvals** in the left menu, under *Quality & compliance* (not on the Dashboard; the Dashboard only shows a short "pending approvals" list). It has two tabs: **Waiting on me** (requests you may decide) and **All requests** (everything, including your own and decided ones).
**Before you start:** sign in as `manager@`. Open **Approvals**.

- [ ] M.1 **Waiting on me** lists pending requests you are allowed to decide (never your own). **All requests** shows everything, including decided ones. If your role may not decide a kind of request (for example QA and count corrections), it never appears under **Waiting on me**.
- [ ] M.2 The **Reference** column names the record in words: a PO number ("PO-24011"), or "Batch MRV24E15, 200 units" for a transfer, or "Batch …, −30 units" for a count correction. No IDs.
- [ ] M.3 On **All requests**, filter by status and type; **Clear filters** returns to the default (Pending).
- [ ] M.4 **Review** `PO-24011` → the **Discussion** shows the demo thread (manager asks about split delivery, procurement answers).
- [ ] M.5 In the review panel of `PO-24011`, type in the **Discussion** box at the bottom and **Post** → your comment appears with your name and time. (Comments are for questions; they do not decide anything.)
- [ ] M.6 In the same panel, leave **Decision comments** empty and press **Approve** → not allowed: a decision always needs a comment for the audit trail.
- [ ] M.7 Approve `PO-24011` with a comment → done; the purchase order page now shows *Approved*. (Approving a **count correction** that is out of date is refused instead: "This count is out of date… Reject it and record a new count." That happens when other counts or issues changed the stock after it was counted, so its difference no longer fits. Reject such counts with a reason.)
- [ ] M.8 **Nobody can approve their own request.**
  1. Sign in as `procurement@` → **Purchase orders** → open the *Draft* `PO-24010` → **Submit** → "Submitted for approval". It now waits for a second person.
  2. Still as `procurement@` → **Approvals** (left menu, under *Quality & compliance*) → **All requests** tab → click **Review** on the `PO-24010` row → the panel shows the request and its discussion, but **no Approve or Reject buttons**, because you asked for it. It is also not under **Waiting on me**.
  3. Sign in as `manager@` → **Approvals** → **Waiting on me** → `PO-24010` is listed → **Review** → type a decision comment → **Approve** → *Approved*.
- [ ] M.9 **Deciding here or on the record's own page is the same.** Two count corrections by Sofia Reyes are waiting (from your L.1 tests).
  1. As `manager@` → **Approvals** → **Waiting on me** → **Review** one count correction → decision comment → **Approve**. If it says "This count is out of date…", press **Reject** with the comment "Out of date, recount" instead: that is the correct handling.
  2. **Transfers & counts → Count adjustments** → the other *Pending* row → **Approve** (or **×** to reject if it is out of date) on that page.
  3. Both rows now show *Completed* or *Rejected*, and both are gone from **Approvals → Waiting on me**.
- [ ] M.10 When nothing is left (decide the last pending count correction too): **Waiting on me** reads "Nothing waiting on you".

---

## N. Cold chain

**What this is for:** sensors report the temperature of every storage location. A reading outside
the zone's range opens an **excursion**; a critical one automatically quarantines the batches stored
there until someone investigates.
**Before you start:** sign in as the person named in each sub-section. Open **Cold chain**.

### N.1 Excursions (`compliance@`)
- [ ] N.1.0 The status filter's first option, *Open or investigating*, lists exactly as many as the dashboard's **Open excursions** tile.
- [ ] N.1.1 Four demo excursions: *Open* critical (WH-DUB / C-REF-02, still ongoing), *Investigating* (WH-BOS / F-FRZ-02), *Resolved* (WH-RTP / C-REF-04), *Closed* (WH-RTP / C-REF-03). Filter by status and severity.
- [ ] N.1.2 Open the critical one → a chart of the readings, the allowed range, the peak and how long it lasted.
- [ ] N.1.3 **Start investigation** with notes (at least 5 characters) → *Investigating*.
- [ ] N.1.4 An excursion can only be resolved once the location is back in range.
  1. As `warehouse@`: **Cold chain → Readings → Manual reading** at WH-DUB / C-REF-02, 5 °C → the reading shows *Normal*.
  2. Sign in as `compliance@` → **Cold chain** → the **Excursions** tab (not Readings) → click the WH-DUB / C-REF-02 excursion (*Open* or *Investigating*) to open its panel.
  3. In the panel, fill **Resolution / root cause** (for example "Door left open during delivery; product stability under review"), set **Product impact** to *Keep in quarantine*, press **Resolve** → status *Resolved*.
  4. **Inventory** → `ADA24D05` is still *Quarantined* (Keep in quarantine leaves it held).
  (Resolving while the location is still out of range → "The location is still out of range…", which is correct.)
- [ ] N.1.5 **A second person must close it.** Still as `compliance@`, open the same (now *Resolved*) excursion → **Close excursion** → refused, because you resolved it. Sign in as `qa@` → **Cold chain → Excursions** → filter *Resolved* → open it → **Close excursion** → *Closed*.
- [ ] N.1.6 **No impact, then QA lifts the hold.** WH-BOS / C-REF-01 has an open excursion (22.2 °C) that quarantined `INS24C07`.
  1. As `warehouse@`: **Manual reading** → location **WH-BOS / C-REF-01** (Boston; WH-DUB also has a C-REF-01, so check the warehouse part) → **5 °C** → the reading shows *Normal*.
  2. As `compliance@`: **Cold chain → Excursions** → open the WH-BOS / C-REF-01 excursion → root cause "Sensor placed next to the door; product within stability data", **Product impact** *No impact (stability data OK)* → **Resolve** → *Resolved*. `INS24C07` is **still quarantined**: resolving records the decision, it does not release stock.
  3. As `qa@`: **Batches** → `INS24C07` → **Lift hold** → reason "Excursion resolved, no impact", your password → the batch goes to *Pending*. (If the location were still out of range, Lift hold is refused: "…still out of its temperature range… resolve the excursion first".)
  4. As `admin@`: the same batch → **Release** with your signature → *Approved* / *Released*; it can be issued again. (Releasing stock after an excursion is two signed QA decisions, kept separate from the investigation.)

### N.2 Readings (`warehouse@`)
- [ ] N.2.1 24 hours of readings per location; filter by location.
- [ ] N.2.2 **Manual reading** at WH-BOS / C-REF-01: 5 °C → recorded. Then 72 °F at an ambient location → recorded and converted to °C.
- [ ] N.2.3 A manual reading of **12 °C** at an **empty** refrigerated location (for example WH-RTP / C-REF-03) → an excursion opens and appears on the Excursions tab.

### N.3 Sensors (`warehouse@`)
- [ ] N.3.1 11 sensors with location, range, last reading and last seen.
- [ ] N.3.2 **Register sensor** at WH-BOS / A-AMB-02, identifier `TL-T<date>` → its **device key is shown once**, with a ready-made curl command; **Copy key** → copied. Confirm you stored it.
- [ ] N.3.3 **(terminal)** Run the curl command (temperature 21) → the sensor's last reading becomes 21 °C and appears on the Readings tab.
- [ ] N.3.4 **Rotate key** → a new key is shown; the old one now fails in curl (401).
- [ ] N.3.5 **Edit** the display name → saved. **Retire** → the sensor is retired.

---

## O. Compliance incidents and rules

**What this is for:** recording quality problems and following them through to a corrective action
(CAPA) and independent closure; plus the rules that set the limits the system's own checks use
(when stock is quarantined, how big a count correction can be without approval, and so on).
**Before you start:** sign in as `compliance@`. Open **Compliance**.

### O.1 Incidents
- [ ] O.1.1 Statuses Open (including automatic ones raised by excursions), Assigned, Resolved, Closed. Filter by status, severity and type.
- [ ] O.1.2 Filter type *Temperature excursion* → open the automatic incident (raised by the system, not a person). Its description names the location, the temperature and the quarantined batch. Nothing else to do here: it shows that excursions create incidents by themselves.
- [ ] O.1.3 **Raise incident** → type Inventory mismatch, severity Medium, related record type *Batch*, then pick the batch from **Related record** (batch numbers, no IDs), a description → raised.
- [ ] O.1.4 **Assign** to Hannah Fischer (the list shows everyone, with their role) with a note → *Assigned*.
- [ ] O.1.5 **Resolve** with a root cause and CAPA (at least 10 characters) → *Resolved*.
- [ ] O.1.6 **Close** as `compliance@` (who resolved it) → refused: "The person who resolved an incident cannot also verify and close it." As `qa@` → *Closed*.
- [ ] O.1.7 The demo *Resolved* incident (Unapproved supplier) can be closed by `qa@` the same way.

### O.2 Rules
**How rules work:** each rule type controls one real check. Only one rule of each type can be on
at a time. With no rule of a type the built-in defaults apply. Turning a rule off does what its
"When off" line says: the cold-chain and count-correction limits fall back to the built-in values,
expiry warnings and low-stock alerts stop, and held stock may be moved (never issued). Supplier
verification is required by GMP, so it is always on. Severity only matters for the two rules that
send alerts (expiry and low stock); the others show "—".

- [ ] O.2.1 Six rules, all **On**, each with a plain description and readable settings (for example "Warn before expiry (days): 90, 60, 30"). *Approved suppliers only* shows **Always on** and has no **Turn off** button. Only *Expiry early warning* and *Low stock alert* show a severity.
- [ ] O.2.2 **New rule**: the dialog says what the chosen type does and what happens **When off**, and the **Settings** box shows plain fields (*Cold-chain*: minutes before quarantine and the critical °C margin; *Expiry*: warning days "90, 60, 30, 7"; *Block transfers*: tick boxes for statuses). Type 0 minutes and **Save rule** → the field is flagged ("must be greater than or equal to 1") and nothing is saved.
- [ ] O.2.3 Save a new rule of a type that already has one on (for example a second *Low stock* rule) → refused: "'Low stock alert' already controls this check. Turn it off first, or edit it instead."
- [ ] O.2.4 **Turn off** on *Approved suppliers only* is not offered. (The server refuses it too: "Supplier verification is required by GMP and cannot be turned off.")
- [ ] O.2.5 **The limits are real.**
  1. As `owner@`: **Compliance → Rules** → **Edit** *Large adjustment approval* → **Units a count may change without approval** = **2** → **Save rule**.
  2. As `warehouse@`: **Inventory** → `INS24C19` at WH-DUB / C-REF-01 → **Record count** → type the On hand **minus 5** (for example 95 → type **90**) → now *Pending* ("sent for second-person approval"), although 5 units applied at once in L.1.1.
  3. Type On hand **minus 1** on another row → applied at once (1 is within 2).
  4. As `owner@`: set the rule back to **10**.
- [ ] O.2.6 **Turning off is real.**
  1. As `owner@`: **Compliance → Rules** → if *Block transfers of quarantined stock* shows **On**, press **Turn off** → its row shows "When off: Held batches can be moved … but can still never be issued."
  2. As `warehouse@`: **Inventory** → find the row `ADA24D05` (red *Quarantined*, WH-DUB / C-REF-02). Use the **⋯** at the end of **that same row** (each row's ⋯ menu opens just below it, over the next row) → **Transfer…** → destination WH-DUB / C-REF-01, quantity 10 → **Request transfer** → accepted (with the rule on, L.2.2 refused it).
  3. Open that row's **⋯** again → the menu offers **Transfer…**, **Record count** and **Movement history**, but **no Issue stock**: moved or not, quarantined stock can never be issued.
  4. **Transfers & counts → Transfers** → the new *Pending* request for `ADA24D05` → **×** cancel it with a reason.
  5. As `owner@`: **Turn on** the rule again → the row shows **On**. Repeat step 2 → refused again.
- [ ] O.2.7 As `qa@`: rules are listed but cannot be changed. (Rules are never deleted: turning one off keeps its history in the audit trail.)

---

## P. Audit trail

**What this is for:** a tamper-evident record of every change: who, what, when, old and new values.
Each entry is chained to the one before it, so any later alteration is detectable.
**Before you start:** sign in as `owner@`. Open **Audit trail**.

- [ ] P.1 Newest first: number, time, action, record, person. Your own actions from this guide are there.
- [ ] P.2 Click an entry → old and new values side by side.
- [ ] P.3 Filters: record type (for example *Batch*), action, person, request ID, from and to date. The text boxes search after you stop typing. **Clear filters** empties everything.
- [ ] P.3a The **Action** box matches words anywhere in the action name: `release` finds batch releases (`BATCH_FINAL_RELEASE_21CFR`), `order approved` finds `PURCHASE_ORDER_APPROVED`, and `purchase_order.created` also works. Nonsense words → no entries.
- [ ] P.4 On a batch entry, "Show this entity's full history" → every change to that batch, in order.
- [ ] P.5 **Verify hash chain** → green "Chain intact" with the number of records checked. How it works: every entry stores a fingerprint (hash) of its own content plus the previous entry's fingerprint. Verify recomputes every fingerprint from the first entry onwards; if anyone had edited or deleted an old entry directly in the database, the fingerprints would stop matching and it would show where the chain breaks. "Chain intact, N records" is the expected result.
- [ ] P.6 Failed signature attempts (J.3.3) are in the trail.
- [ ] P.7 As `auditor@` (Viewer) the page is not available; as `qa@` it is, including **Verify**.

---

## Q. Notifications and email

**What this is for:** alerts for the people who need to act (recalls, excursions, approvals).
**Before you start:** sign in as `owner@`.

- [ ] Q.1 The bell shows an unread count; opening it lists recent alerts with severity and "View all notifications".
- [ ] Q.2 **Mark all read** in the bell → the count goes to 0.
- [ ] Q.3 Bell → **View all notifications** opens the **Notifications** page. There: the first filter switches *Read and unread* / *Unread only*; the second filters by severity; **Clear filters** resets. **Mark read** on one row → it loses its unread dot. **Mark all read** → every row is read.
- [ ] Q.4 Cause an event (recall a test batch, or open an excursion as in N.2.3) → within about 30 seconds the bell count rises for the people who should hear about it.
- [ ] Q.5 Mailpit has the emails for critical events (recall, excursion) and the password-reset emails from A.5.

---

## R. Reports and exports

**What this is for:** ready-made operational and compliance reports, exportable to CSV or Excel.
**Before you start:** sign in as `owner@` or `inventory@`. Open **Reports**.

- [ ] R.1 Eight reports: Inventory valuation, Stock movements, Expiry exposure, Temperature excursions, Compliance incidents, Purchasing, Supplier performance, Warehouse utilisation. Each shows demo data.
- [ ] R.2 Filters (from and to date, warehouse, product, supplier) wrap neatly and change the results; **Clear filters** resets; impossible filters → "No data for these filters". **Refresh** reloads.
- [ ] R.3 **CSV** → the export is queued and appears under **Your exports** (below the report), moving from pending to completed. The report table scrolls sideways inside its card; nothing covers it.
- [ ] R.4 **Excel** → the same; the `.xlsx` opens in Excel or LibreOffice with the same rows as the screen.
- [ ] R.5 **Your exports** lists the six demo exports and yours; **Download** works for each.
- [ ] R.6 As `procurement@`: reports are readable but there are no export buttons.

---

## S. System health

**What this is for:** PharmaTrace sends events (a batch released, a recall) to connected systems
through a queue. This page shows whether they are getting through, and lets an administrator resend
any that failed.
**Before you start:** sign in as `owner@`. Open **System health**.

- [ ] S.1 Tiles: **Waiting to send**, **Delivered**, **Failed**, **Oldest waiting** ("How long the oldest event has waited"). Waiting stays near 0 and Delivered grows as you work.
- [ ] S.2 **Failed events** normally reads "No failed events. Every event was delivered."
- [ ] S.3 **(optional, terminal)** `docker compose stop rabbitmq`, do a few actions (for example issue stock), watch **Waiting to send** rise; `docker compose start rabbitmq` → within a minute it drains back to 0. Your actions still succeed during the outage.
- [ ] S.4 If any events failed: **Resend** one, or pick an event type and **Resend all**.

---

## T. Users and roles

**What this is for:** who can sign in, and what each role is allowed to do.
**Before you start:** sign in as `owner@`. Open **Users & roles**.

### T.1 Users
- [ ] T.1.1 12 demo users. Search by name or email (the **×** clears it); filter by role and status (*Active* / *Deactivated*; Victor Hale is deactivated). **Clear filters** resets.
- [ ] T.1.2 **Invite user** → first and last name, your own test email (any address works: mail goes to Mailpit), a role → **Send invitation** → "Invitation sent to …". There is no password field: the person chooses their own. The list shows them as **Invited**.
- [ ] T.1.3 Mailpit (http://localhost:8026) → the email "You're invited to Meridian Biologics 2 on PharmaTrace" → **Set your password** → the page says "Welcome to PharmaTrace" → set a password → sign in with it in a private window → works; the menu matches the role (section C). The same link a second time → the page says "This invitation link has already been used or has expired." with **Go to sign in**; no password form. The row menu offered **Resend invitation** while they were *Invited*; after their first sign-in it is gone and they show *Active*.
- [ ] T.1.4 Change their role while they are signed in (private window) → on their next click or refresh they land on the sign-in page with "Your session ended. Please sign in again." (no endless refreshing) → they sign in again → their menu matches the new role.
- [ ] T.1.5 **Deactivate** them with a reason → the dialog warns they will be signed out everywhere → their private window lands on the sign-in page ("Your session ended…") on its next click or refresh, with no endless refreshing; signing in is then refused. Closing the tab and opening a new one also shows the sign-in page.
- [ ] T.1.6 **Reactivate** → they can sign in again.
- [ ] T.1.7 As `manager@`: the list is visible, but no Add user, Deactivate or role change.

### T.2 Roles and permissions
- [ ] T.2.1 **Roles & permissions**: the 10 built-in roles are read-only ("Create a custom role to tailor permissions").
- [ ] T.2.2 **Custom role** "Night Shift" → tick *inventory.read* and *temperature.read* → **Save** → saved; affected users must sign in again.
- [ ] T.2.3 Give a test user this role → after signing in they see only Dashboard, Inventory, Transfers & counts and Cold chain.
- [ ] T.2.4 **Delete** the role while someone has it → not possible. Move the user to another role → **Delete** works.

---

## U. API keys

**What this is for:** keys that let other systems (an ERP, a BI tool) read or write data without a
person signing in. A key is shown once and never stored in readable form.
**Before you start:** sign in as `owner@`. Open **API keys**.

- [ ] U.1 Demo keys "ERP integration (read-only)" and "BI dashboard" are active; **Show revoked** reveals "Legacy WMS bridge". Only the prefix of each key is shown; "Never" where a key was never used or never expires.
- [ ] U.2 **New key** "Test sync", expiry *In 30 days*, a few permissions (include *product.read*) → **Create key** → the full key is shown **once**, with a ready-made curl command below it; **Copy key** → copied; **Done**.
- [ ] U.3 Reload → the full key is not visible anywhere.
- [ ] U.4 **(terminal)** Run the curl command from U.2 (or `curl -H "X-API-Key: <key>" http://localhost:8000/api/v1/products`) → JSON with the products.
- [ ] U.5 **Revoke** → the same curl returns 401.

---

## V. Account settings and sessions

**What this is for:** your own profile, password and signed-in devices.
**Before you start:** account menu → **Account settings**. Use a test user for V.4 so the demo password stays as in Part 0.3.

- [ ] V.1 **Profile**: email, role, organization, **licence number** and last sign-in are listed. Change first name and mobile (`+14155550100`) → saved; the name in the top bar changes. Then type `12345` in the mobile field and save → not saved: a mobile number must be in international format (a `+`, the country code, then the number, like `+14155550100`), and the field says so.
- [ ] V.2 **Password**: each rule has its own message: "At least 12 characters", "Add a lowercase letter", "Add an uppercase letter", "Add a digit", "Add a symbol", "Passwords do not match".
- [ ] V.3 Wrong current password → refused.
- [ ] V.4 Valid change → you are asked to sign in again → sign in with the new password.
- [ ] V.5 **Sessions**: sign in as the same user in a second browser → in the first, **Sign out everywhere** → the second browser's next click sends it to sign in.

---

## W. Full lifecycle in a brand-new organization

**What this is for:** proving a new customer can do everything with no demo data.
**Before you start:** sign in as the owner of **Northwind Pharma Test** (A.4.4). Part 2 is the
short version of this. Use the test data below so every step has something ready to type. (Emails use `example.com`, a domain reserved for testing; addresses ending in `.test` are refused as invalid.) All
emails go to Mailpit (http://localhost:8026); use one private window per person so you can stay
signed in as several people at once.

**W test data**

| What | Value |
|---|---|
| Procurement officer | Grace Holt, `grace.holt@northwind.example.com`, role *Procurement officer* |
| Warehouse staff | Leo Park, `leo.park@northwind.example.com`, role *Warehouse staff* |
| QA officer | Nadia Rahman, `nadia.rahman@northwind.example.com`, role *QA officer* |
| Manager | Owen Price, `owen.price@northwind.example.com`, role *Manager* (approves purchase orders, counts and transfers; *Inventory manager* cannot approve purchase orders) |
| Compliance officer | Ruth Adeyemi, `ruth.adeyemi@northwind.example.com`, role *Compliance officer* |
| Password for each (set from the invite) | `Northwind-Test-2026!` |
| Warehouse | code `NW-LDN`, name *Northwind London DC*, London, United Kingdom |
| Ambient location | code `A-AMB-01`, zone A, shelf 1, bin 1, *Ambient 15–25 °C*, capacity 5,000 |
| Second ambient location | code `A-AMB-02`, zone A, shelf 1, bin 2, *Ambient 15–25 °C*, capacity 5,000 (for the transfer in W.7) |
| Refrigerated location | code `C-REF-01`, zone C, shelf 1, bin 1, *Refrigerated 2–8 °C*, capacity 2,000 |
| Category | *Analgesics* |
| Product 1 (ambient) | SKU `NW-PCM-500`, *Paracetamol 500 mg Tablets*, tablet, Tablet, Ambient 15–25 °C, reorder level 200 |
| Product 2 (2–8 °C) | SKU `NW-INS-100`, *Insulin Aspart 100 U/mL Vial*, vial, Vial, Refrigerated 2–8 °C, reorder level 50 |
| Supplier | *Thames Pharma Supplies Ltd*, code `THAMES`, contact Sarah Cole, `orders@thames-pharma.example.com`, `+442071234567`, licence `UK-WDA-12345`, United Kingdom |
| Purchase order | supplier Thames; line 1: NW-PCM-500 × 1,000 at 0.05; line 2: NW-INS-100 × 200 at 12.50; currency GBP; expected delivery a week from today |
| Delivery (W.5) | received in full; Paracetamol → batch `NWP-001`, lot `L-PCM-001`, expiry two years ahead, to `A-AMB-01`; Insulin → batch `NWI-001`, lot `L-INS-001`, expiry one year ahead, to `C-REF-01` |
| Stock work (W.7) | FEFO check for NW-PCM-500 × 100; **Issue** 100 of `NWP-001` (purpose Dispatch); count `NWP-001` at 895 (5 fewer → applied); count `NWI-001` at 180 (20 fewer → manager approves); transfer 50 of `NWP-001` from `A-AMB-01` to `A-AMB-02` (Leo requests, Owen approves, Leo starts and completes) |
| Sensor (W.8) | identifier `NW-SENSOR-01`, location `C-REF-01`, limits 2 to 8 °C. Copy the device key shown once. |
| Readings (W.8) | normal: 5 °C; out of range: 12 °C (then 5 °C to bring it back before resolving) |
| Incident (W.9) | type *Inventory mismatch*, severity *Medium*, record *Batch* `NWP-001`, "Count differed from the system by 5 tablets after the first cycle count." Assign to Ruth; Ruth resolves; Nadia closes. |

W.8 readings with curl (replace the key):
```bash
curl -s -X POST http://localhost:8000/api/v1/temperature/ingest -H 'Content-Type: application/json'   -d '{"device_identifier":"NW-SENSOR-01","api_key":"<device key>","temperature":5}'
curl -s -X POST http://localhost:8000/api/v1/temperature/ingest -H 'Content-Type: application/json'   -d '{"device_identifier":"NW-SENSOR-01","api_key":"<device key>","temperature":12}'
```

- [ ] W.1 Users: invite a procurement officer, a warehouse operator, a QA officer, a manager and a compliance officer, and set each one's password from the Mailpit email (T.1.2–T.1.3).
- [ ] W.2 Master data: a warehouse with an ambient and a refrigerated location (F); a category; two products, one ambient and one 2–8 °C (E).
- [ ] W.3 Supplier: procurement creates it; QA reviews and approves it (G).
- [ ] W.4 Purchase order (H):
  1. As Grace: **Purchase orders** → **New purchase order** → fill it in from the test data → **Create**. It opens as *Draft*.
  2. Still as Grace: press **Submit** at the top of the order → toast "Submitted for approval"; the status becomes *Pending approval*. (Until this, no one sees an Approve button.)
  3. As Owen (role *Manager*; if you invited him as *Inventory manager*, first, as the owner: **Users & roles** → the **⋯** button on Owen's row → under *Change role* pick *Manager*; Owen then signs in again): **Approvals** in the left menu (or **Purchase orders** → the order) → **Approve** → the status becomes *Approved*.
- [ ] W.5 Delivery (I). Each receipt becomes one batch, so the two products are received separately:
  1. As Leo: **Purchase orders** → `PO-TEST-10` (*Approved*) → **Receive goods**. Warehouse *Northwind London DC*; change the receipt number to `GRN-PO-TEST-10-A`. Paracetamol: put-away `A-AMB-01`, received **1000**. Insulin: received **0** (a line left at 0 is not received now) → **Log receipt**. The app opens the new **receipt**, whose status is *Pending* (waiting for QA inspection). The **order** itself is now *Partially received* (see it under **Purchase orders**).
  2. Still as Leo: **Purchase orders** → `PO-TEST-10` (*Partially received*; **Receive goods** is still offered because Insulin is outstanding) → **Receive goods** → only Insulin is listed. Change the receipt number to `GRN-PO-TEST-10-B`; put-away `C-REF-01`, received **200** → **Log receipt**. The order becomes *Received*.
  3. As Nadia: **Receiving** (left menu) → `GRN-PO-TEST-10-A` → **Inspect** → result *Passed*, a short observation → **Record result**. Then **Accept** → batch `NWP-001`, lot `L-PCM-001`, expiry two years ahead, accept qty 1000 → **Accept** → "Accepted: batch created, pending release".
  4. As Nadia: `GRN-PO-TEST-10-B` → **Inspect** *Passed* → **Record result** → **Accept** → batch `NWI-001`, lot `L-INS-001`, expiry one year ahead, accept qty 200 → **Accept**.
  5. **Batches** now lists `NWP-001` and `NWI-001`, both *Pending* / *Unreleased*.
- [ ] W.6 Release (J). Leo received the goods and Nadia inspected them, so neither may release; the owner does:
  1. As the owner: **Batches** → `NWP-001` → **Release** → signature meaning *Final release*, release notes "Inspection passed, documents complete", your password → *Approved* / *Released*. The certificate card shows *Issued* after a few seconds (refresh).
  2. The same for `NWI-001`.
  3. (Optional check) As Nadia: open either batch → **Release** is refused because she inspected it.
- [ ] W.7 Stock (K, L). All as Leo unless another person is named:
  1. **Inventory** → **FEFO allocation** → product *Paracetamol 500 mg Tablets*, quantity 100 → the plan takes 100 from `NWP-001` → "Fully covered". This is only a picking plan, so there is nothing to execute: press **Done**. (Issuing happens in step 2.)
  2. **Inventory** → the **⋯** on the `NWP-001` row → **Issue stock** → 100, purpose *Dispatch*, a reason → **Issue** → On hand 900.
  3. The **⋯** on `NWP-001` → **Record count** → counted **895** (5 fewer) → applied at once (*Completed*), On hand 895.
  4. The **⋯** on `NWI-001` → **Record count** → counted **180** (20 fewer) → *Pending*, "sent for second-person approval".
  5. As Owen: **Approvals** → **Waiting on me** → the count for `NWI-001` → **Review** → a decision comment → **Approve** → On hand 180.
  6. As Leo: the **⋯** on `NWP-001` → **Transfer…** → destination `A-AMB-02`, quantity 50 → **Request transfer** → *Pending*.
  7. As Owen: **Transfers & counts → Transfers** → that row → **Approve** (or via **Approvals**) → *Approved*.
  8. As Leo: the same row → **Start** → *In transit* → **Complete** → *Completed*. **Inventory** shows `NWP-001` with 845 at `A-AMB-01` and 50 at `A-AMB-02`.
- [ ] W.8 Cold chain (N). Send the 5 °C reading in step 4 within **15 minutes** of the 12 °C one; after 15 minutes out of range the stock at `C-REF-01` (`NWI-001`) is quarantined automatically.
  1. As Leo: **Cold chain → Sensors** → **Register sensor** → identifier `NW-SENSOR-01`, location `C-REF-01`, limits 2 to 8 °C → the device key is shown once → **Copy key** and keep it.
  2. In a terminal, run the first curl command from the top of section W with your key (5 °C) → it prints the saved reading (with `"status":"NORMAL"`); the sensor's last reading is 5 °C.
  3. Run the second curl command (12 °C) → **Cold chain → Excursions** shows a new *Open* excursion at `C-REF-01`.
  4. Run the first command again (5 °C) → the location is back in range.
  5. As Ruth: open that excursion → **Start investigation** with notes → *Investigating* → fill **Resolution / root cause** ("Door left open during unloading; 4 minutes out of range"), **Product impact** *No impact* → **Resolve** → *Resolved*.
  6. As Nadia: the same excursion → **Close excursion** → *Closed*. (Ruth trying to close it is refused: a second person must close.)
- [ ] W.9 Incident (O):
  1. As Nadia: **Compliance → Incidents** → **Raise incident** → type *Inventory mismatch*, severity *Medium*, related record type *Batch*, **Related record** `NWP-001`, description "Count differed from the system by 5 tablets after the first cycle count." → raised (*Open*).
  2. Still as Nadia: open it → **Assign** to Ruth Adeyemi with a note → *Assigned*.
  3. As Ruth: open it → **Resolve** with a root cause and CAPA of at least 10 characters → *Resolved*.
  4. As Nadia: **Close incident** → *Closed*. (Ruth trying to close it is refused.)
- [ ] W.10 Reports (R): as the owner: **Reports** → *Inventory valuation* → it lists `NWP-001` and `NWI-001` → **Excel** → "Export queued" → under **Your exports** it becomes *Completed* → download it and open it in Excel; the rows match the screen.
- [ ] W.11 Audit (P): as the owner: **Audit trail** → **Verify hash chain** → "Chain intact". The list shows the steps above with the right names (Grace created and submitted the PO, Owen approved it, Leo received, Nadia inspected, the owner released, and so on). Filter **Record type** *Batch* to see the batch history.
- [ ] W.12 Isolation:
  1. As the Northwind owner: **Batches** → search `INS24C` → "No batches"; **Inventory**, **Suppliers** and **Users & roles** show only Northwind data.
  2. Sign in to Meridian Biologics 2 (`owner@meridian2.example.com`) → **Batches** → search `NWP` → nothing; **Suppliers** has no *Thames Pharma Supplies Ltd*.
  3. Copy the address of `NWP-001`'s page (it ends in `/batches/<id>`), open it while signed in to Meridian 2 → "not found".

---

## X. Security behaviour

**What this is for:** checking that protection is real and not just hidden buttons.

**Script for X.2–X.7:** with the backend and the web console running,
```bash
cd ~/pharmatrace/backend && ./scripts/security_checks.sh
```
It signs in as several demo users through the web console, prints PASS or FAIL for each check
and a total at the end. It creates one throw-away user (`x6-<number>@meridian2.example.com`) to
prove deactivation, and leaves it deactivated. X.1 (cookies in the browser) is still checked by hand.

- [ ] X.1 **No token in the browser.** Developer tools → Application → Cookies: `pt_access` and `pt_refresh` are **HttpOnly**. Local storage and session storage hold no token; `document.cookie` in the console does not show them.
- [ ] X.2 **The server enforces permissions.** As `auditor@`, open http://localhost:3001/api/backend/api/v1/users → 403. As `warehouse@`, open http://localhost:3001/admin/users → an access message or empty state, never real user data.
- [ ] X.3 **The proxy is narrow.** http://localhost:3001/api/backend/metrics → 404; only `/api/v1/…` is forwarded.
- [ ] X.4 **Organizations are isolated.** Copy a batch ID from the demo, sign in to Northwind, open `/batches/<that id>` → not found.
- [ ] X.5 **Session renewal.** Leave the console open for more than 15 minutes, then click around → you stay signed in.
- [ ] X.6 **Sign out everywhere** (V.5) and **deactivating a user** (T.1.5) both end other sessions.
- [ ] X.7 **Security headers.** Developer tools → Network → any page → `X-Frame-Options: DENY` and `X-Content-Type-Options: nosniff`.

---

## Y. Errors, empty states, phones and keyboard

- [ ] Y.1 http://localhost:3001/does-not-exist → the "not found" page with a link back to the dashboard.
- [ ] Y.2 **Backend down:** `./start.sh stop` while signed in → the next action shows a readable message ("Something went wrong on our side", or "This information couldn't be loaded" with **Try again**), never a white screen or raw error codes. `./start.sh -d` → **Try again** works.
- [ ] Y.3 **Error messages** throughout are plain sentences in a toast at the bottom right that closes by itself. They never show codes such as `LOCATION_CODE_TAKEN` or "Value error".
- [ ] Y.4 Empty states: the Northwind organization (before W) shows a friendly "No …" message on every list.
- [ ] Y.5 **Phone width**: press F12 → click the phone/tablet icon (**Toggle device toolbar**) → pick *iPhone SE* or type width 375. Then: the dark left-hand menu is gone and a **☰ button** (its label is "Open menu") appears at the top left; pressing it slides the menu in, choosing a page closes it. Filter dropdowns sit two per row; wide tables scroll sideways inside their card; dialogs fit the screen.
- [ ] Y.6 **Pagination:** lists longer than one page show "Showing 1–25 of N" with numbered pages; a single page shows "N results" only.
- [ ] Y.7 **Keyboard:** Tab on a fresh page → "Skip to content" appears first. In dialogs Tab stays inside and Esc closes (or asks before discarding your changes). Everything works without a mouse.
- [ ] Y.8 Loading: lists show grey placeholder rows; buttons show a spinner while saving and cannot be clicked twice.
- [ ] Y.9 **Double submit:** click Issue or Approve twice quickly → only one movement or decision is recorded (check Movement history or the audit trail).
- [ ] Y.10 Zoom the browser to 200 % → pages remain usable.

---

## Z. Wrap-up

- [ ] Z.1 Audit trail → **Verify hash chain** still reports "Chain intact" in both organizations.
- [ ] Z.2 System health: Waiting to send near 0, Failed 0 (or explained).
- [ ] Z.3 Logs: `backend/logs/backend.log` and the frontend log have no unexpected errors (`grep -i error`).
- [ ] Z.4 Every unticked box is in the Issue log below, and the progress tracker (Part 3) is up to date.

---

## Issue log

| # | Step | What happened | Expected | Screenshot / log line |
|---|---|---|---|---|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
