# ruff: noqa: E501  (reference data tables and demo text read better on one line)
"""
Demo data seed: fills one demo organization with realistic data in every workflow state.

Everything goes through the public HTTP API, so every record carries the same audit trail,
signatures, outbox events and notifications that a real user would produce. The only
exception is the optional last step (``--skip-time-travel`` turns it off), which edits two
things in the database that the API cannot fake:
  * deliveries are dated a week back. Sensor readings are back-filled for the last 24 hours,
    but a seed creates every batch "now", after those readings, so no batch would have any
    temperature history. Moving receipt/batch/stock creation times back fixes that.
  * to show an EXPIRED batch without waiting months, one batch's expiry date moves into the
    past and the normal expiry sweep runs, which records the expiry in the ledger.

Run from ``backend/`` while the stack is up (``docker compose up -d``):

    .venv/bin/python scripts/seed_demo.py
    .venv/bin/python scripts/seed_demo.py --api http://localhost:8000 --org-suffix 2

The seed is idempotent per organization: if the demo owner can already sign in, it prints
the logins and stops. Use ``--org-suffix`` to create an additional, separate demo tenant.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

PASSWORD = "PharmaDemo2026!"
TODAY = date.today()
NOW = datetime.now(UTC).replace(microsecond=0)


class SeedError(RuntimeError):
    pass


# --------------------------------------------------------------------------- HTTP client
@dataclass
class Session:
    """One signed-in demo user."""

    http: httpx.Client
    label: str
    token: str | None = None
    user: dict[str, Any] = field(default_factory=dict)

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        params: dict[str, Any] | None = None,
        ok: tuple[int, ...] = (200, 201, 202, 204),
        headers: dict[str, str] | None = None,
    ) -> Any:
        hdrs = dict(headers or {})
        if self.token:
            hdrs["Authorization"] = f"Bearer {self.token}"
        if method != "GET":
            hdrs.setdefault("Idempotency-Key", f"seed-{uuid.uuid4()}")
        for _ in range(10):
            r = self.http.request(method, path, json=body, params=params, headers=hdrs)
            if r.status_code != 429:
                break
            wait = int(r.headers.get("Retry-After", "5") or 5)
            print(f"   rate limited ({self.label} {method} {path}); waiting {wait}s")
            time.sleep(wait + 1)
        if r.status_code not in ok:
            raise SeedError(f"{self.label}: {method} {path} -> {r.status_code}\n{r.text[:800]}")
        return r.json() if r.content else None

    def get(self, path: str, **params: Any) -> Any:
        return self.call("GET", path, params={k: v for k, v in params.items() if v is not None})

    def post(self, path: str, body: Any = None, **kw: Any) -> Any:
        return self.call("POST", path, body if body is not None else {}, **kw)

    def patch(self, path: str, body: Any) -> Any:
        return self.call("PATCH", path, body)

    def delete(self, path: str) -> Any:
        return self.call("DELETE", path)

    def items(self, path: str, **params: Any) -> list[dict[str, Any]]:
        data = self.get(path, limit=100, **params)
        return data["items"] if isinstance(data, dict) and "items" in data else data


def step(title: str) -> None:
    print(f"\n== {title}")


DELIVERY_BACKDATE = timedelta(days=7)


async def backdate_deliveries(session: Any, org_id: str) -> int:
    """Moves one organization's receipts, batches and stock rows a week into the past.

    Only creation timestamps move (plus receipt ``received_at``); quantities, statuses and the
    audit ledger are untouched. Safe to run once per seeded organization.
    """
    from sqlalchemy import text

    moved = 0
    for table, columns in (
        ("goods_receipts", ("received_at", "created_at", "updated_at")),
        ("batches", ("created_at", "updated_at")),
        ("inventory", ("created_at", "updated_at")),
    ):
        assignments = ", ".join(f"{c} = {c} - make_interval(days => :days)" for c in columns)
        result = await session.execute(
            text(f"UPDATE {table} SET {assignments} WHERE organization_id = :org"),  # noqa: S608
            {"days": DELIVERY_BACKDATE.days, "org": org_id},
        )
        moved += result.rowcount or 0
    return moved


# --------------------------------------------------------------------------- reference data
ROLES = [
    ("ADMIN", "admin", "Grace", "Okafor"),
    ("INVENTORY_MANAGER", "inventory", "Marcus", "Lindqvist"),
    ("WAREHOUSE_STAFF", "warehouse", "Sofia", "Reyes"),
    ("PROCUREMENT_OFFICER", "procurement", "Daniel", "Mensah"),
    ("QA_OFFICER", "qa", "Hannah", "Fischer"),
    ("COMPLIANCE_OFFICER", "compliance", "Amara", "Nwosu"),
    ("MANAGER", "manager", "Thomas", "Brennan"),
    ("LAB_TECHNICIAN", "lab", "Yuki", "Tanaka"),
    ("VIEWER", "auditor", "Elena", "Rossi"),
]

# code, name, temperature controlled, city, country, locations [(code, zone, temp_zone, capacity)]
WAREHOUSES = [
    (
        "WH-BOS",
        "Boston Central Distribution Center",
        True,
        "Boston",
        "US",
        [
            ("A-AMB-01", "A", "AMBIENT_15_25C", 20000),
            ("A-AMB-02", "A", "AMBIENT_15_25C", 20000),
            ("C-REF-01", "C", "REFRIGERATED_2_8C", 5000),
            ("C-REF-02", "C", "REFRIGERATED_2_8C", 5000),
            ("F-FRZ-01", "F", "FROZEN_MINUS_20C", 3000),
            ("F-FRZ-02", "F", "FROZEN_MINUS_20C", 3000),
        ],
    ),
    (
        "WH-RTP",
        "Research Triangle Cold Chain Hub",
        True,
        "Durham",
        "US",
        [
            ("U-ULT-01", "U", "ULTRA_LOW_MINUS_80C", 4000),
            ("U-ULT-02", "U", "ULTRA_LOW_MINUS_80C", 4000),
            ("N-LN2-01", "N", "CRYO_LN2", 200),
            ("C-REF-03", "C", "REFRIGERATED_2_8C", 3000),
            ("C-REF-04", "C", "REFRIGERATED_2_8C", 3000),
        ],
    ),
    (
        "WH-DUB",
        "Dublin EU Distribution Centre",
        True,
        "Dublin",
        "IE",
        [
            ("A-AMB-01", "A", "AMBIENT_15_25C", 15000),
            ("C-REF-01", "C", "REFRIGERATED_2_8C", 4000),
            ("C-REF-02", "C", "REFRIGERATED_2_8C", 4000),
        ],
    ),
]

CATEGORIES = [
    ("Vaccines", "Prophylactic vaccines, including mRNA and live attenuated products"),
    ("Biologics", "Monoclonal antibodies and recombinant proteins"),
    ("Anti-infectives", "Antibiotics for oral and parenteral use"),
    ("Analgesics", "Pain and fever management"),
    ("Cell & Gene Therapy", "Autologous cell therapies stored in liquid nitrogen"),
    ("Parenteral Solutions", "Infusion fluids and injectables"),
]

TEMP = {
    "AMBIENT_15_25C": (15, 25),
    "REFRIGERATED_2_8C": (2, 8),
    "FROZEN_MINUS_20C": (-25, -15),
    "ULTRA_LOW_MINUS_80C": (-85, -70),
    "CRYO_LN2": (-196, -150),
}

# key, sku, name, generic, strength, dosage form, uom, storage zone, category, reorder level
PRODUCTS = [
    (
        "amox",
        "SKU-AMX-500",
        "Amoxil 500 mg Capsules",
        "Amoxicillin",
        "500 mg",
        "CAPSULE",
        "capsule",
        "AMBIENT_15_25C",
        "Anti-infectives",
        1500,
    ),
    (
        "pcm",
        "SKU-PCM-500",
        "Panadol 500 mg Tablets",
        "Paracetamol",
        "500 mg",
        "TABLET",
        "tablet",
        "AMBIENT_15_25C",
        "Analgesics",
        3000,
    ),
    (
        "ibu",
        "SKU-IBU-100S",
        "Ibuprofen 100 mg/5 mL Oral Suspension",
        "Ibuprofen",
        "100 mg/5 mL",
        "SUSPENSION",
        "bottle",
        "AMBIENT_15_25C",
        "Analgesics",
        200,
    ),
    (
        "cef",
        "SKU-CEF-1G",
        "Ceftriaxone 1 g Powder for Injection",
        "Ceftriaxone",
        "1 g",
        "POWDER",
        "vial",
        "AMBIENT_15_25C",
        "Anti-infectives",
        400,
    ),
    (
        "ond",
        "SKU-OND-2ML",
        "Ondansetron 2 mg/mL Ampoules",
        "Ondansetron",
        "2 mg/mL",
        "AMPOULE",
        "ampoule",
        "AMBIENT_15_25C",
        "Parenteral Solutions",
        300,
    ),
    (
        "nacl",
        "SKU-NACL-500",
        "Sodium Chloride 0.9% Infusion 500 mL",
        "Sodium chloride",
        "0.9%",
        "SOLUTION",
        "bag",
        "AMBIENT_15_25C",
        "Parenteral Solutions",
        800,
    ),
    (
        "ins",
        "SKU-INS-GLA",
        "Insulin Glargine 100 U/mL Pre-filled Pen",
        "Insulin glargine",
        "100 U/mL",
        "PREFILLED_SYRINGE",
        "pen",
        "REFRIGERATED_2_8C",
        "Biologics",
        600,
    ),
    (
        "ada",
        "SKU-ADA-40",
        "Adalimumab 40 mg Pre-filled Syringe",
        "Adalimumab",
        "40 mg/0.4 mL",
        "PREFILLED_SYRINGE",
        "syringe",
        "REFRIGERATED_2_8C",
        "Biologics",
        150,
    ),
    (
        "var",
        "SKU-VAR-LIVE",
        "Varicella Live Vaccine",
        "Varicella zoster virus (live)",
        "1350 PFU",
        "VIAL",
        "vial",
        "FROZEN_MINUS_20C",
        "Vaccines",
        300,
    ),
    (
        "mrna",
        "SKU-MRNA-30",
        "Spikevax mRNA COVID-19 Vaccine",
        "Elasomeran",
        "30 mcg/0.3 mL",
        "VIAL",
        "vial",
        "ULTRA_LOW_MINUS_80C",
        "Vaccines",
        800,
    ),
    (
        "cart",
        "SKU-CART-01",
        "Autologous CAR-T Cell Suspension",
        "Tisagenlecleucel",
        "1.2e8 cells",
        "SUSPENSION",
        "bag",
        "CRYO_LN2",
        "Cell & Gene Therapy",
        2,
    ),
]

# key, code, name, country, final status
SUPPLIERS = [
    ("northbridge", "SUP-NBR", "Northbridge Biologics Ltd", "GB", "APPROVED"),
    ("helix", "SUP-HLX", "Helix Vaccines GmbH", "DE", "APPROVED"),
    ("andes", "SUP-AND", "Andes Generics S.A.", "CL", "APPROVED"),
    ("cryocell", "SUP-CRY", "CryoCell Therapeutics Inc.", "US", "APPROVED"),
    ("coastal", "SUP-CST", "Coastal Medical Distributors", "US", "SUSPENDED"),
    ("baltic", "SUP-BLT", "Baltic Pharma Supplies UAB", "LT", "UNDER_REVIEW"),
    ("pacific", "SUP-PAC", "Pacific API Traders Pte Ltd", "SG", "PENDING"),
    ("rapid", "SUP-RPD", "Rapid Meds Wholesale LLC", "US", "REJECTED"),
]


RULE_DESCRIPTIONS = {
    "Cold-chain threshold": (
        "Quarantines stock in a location out of range for 15 minutes, or at once if a reading is 5 °C or more outside."
    ),
    "Expiry early warning": ("Warns 90, 60, 30 and 7 days before a batch with stock expires."),
    "Large adjustment approval": (
        "Stock count corrections of more than 10 units need a second person's approval."
    ),
    "Approved suppliers only": ("Purchase orders can only be placed with approved suppliers."),
    "Low stock alert": ("Alerts buyers when a product's usable stock falls to its reorder level."),
    "Block transfers of quarantined stock": (
        "Stops quarantined, recalled, rejected, expired or unreleased stock from being moved."
    ),
}


# --------------------------------------------------------------------------- seeder
class Seeder:
    def __init__(self, api: str, suffix: str, time_travel: bool) -> None:
        self.http = httpx.Client(base_url=api.rstrip("/") + "/api/v1", timeout=60)
        self.suffix = suffix
        self.time_travel = time_travel
        tag = f"-{suffix}" if suffix else ""
        self.domain = f"meridian{suffix}.example.com"
        self.org_name = f"Meridian Biologics{' ' + suffix if suffix else ''}"
        self.tag = tag
        self.s: dict[str, Session] = {}
        self.org_id = ""
        self.loc: dict[str, str] = {}  # "WH-BOS/A-AMB-01" -> id
        self.wh: dict[str, str] = {}
        self.cat: dict[str, str] = {}
        self.prod: dict[str, str] = {}
        self.sup: dict[str, str] = {}
        self.batch: dict[str, dict[str, Any]] = {}  # key -> {"id", "inventory", "number"}
        self.receipt_no = 0

    # ------------------------------------------------------------------ helpers
    def email(self, local: str) -> str:
        return f"{local}@{self.domain}"

    def login(self, label: str, email: str) -> Session:
        sess = Session(self.http, label)
        tok = sess.post(
            "/auth/login",
            {"email": email, "password": PASSWORD, "organization_id": self.org_id or None},
        )
        sess.token = tok["access_token"]
        sess.user = sess.get("/auth/me")
        return sess

    def next_receipt(self) -> str:
        self.receipt_no += 1
        return f"GRN{self.tag}-{TODAY:%y%m}-{self.receipt_no:03d}"

    def signed(self, meaning: str, reason: str) -> dict[str, str]:
        return {"reauth_password": PASSWORD, "signature_meaning": meaning, "reason": reason}

    # ------------------------------------------------------------------ 1. tenant + users
    def tenant(self) -> bool:
        step("Organization and users")
        probe = Session(self.http, "probe")
        try:
            probe.post(
                "/auth/login", {"email": self.email("owner"), "password": PASSWORD}, ok=(200,)
            )
            print(f"   {self.org_name} already exists; nothing to seed.")
            return False
        except SeedError:
            pass
        profile = probe.post(
            "/auth/register",
            {
                "organization_name": self.org_name,
                "legal_name": f"Meridian Biologics{' ' + self.suffix if self.suffix else ''} Holdings Inc.",
                "license_number": f"FDA-DEMO-{uuid.uuid4().hex[:8].upper()}",
                "admin_email": self.email("owner"),
                "admin_password": PASSWORD,
                "admin_first_name": "Olivia",
                "admin_last_name": "Carter",
            },
        )
        self.org_id = profile["organization_id"]
        owner = self.s["owner"] = self.login("owner", self.email("owner"))
        print(f"   organization {self.org_name} ({self.org_id})")

        for role, local, first, last in ROLES:
            owner.post(
                "/users",
                {
                    "email": self.email(local),
                    "password": PASSWORD,
                    "first_name": first,
                    "last_name": last,
                    "role_name": role,
                    "phone": "+1 617 555 0100",
                },
            )
        # A second warehouse operator: receipts are received by one person and inspected by another.
        owner.post(
            "/users",
            {
                "email": self.email("warehouse2"),
                "password": PASSWORD,
                "first_name": "Liam",
                "last_name": "O'Brien",
                "role_name": "WAREHOUSE_STAFF",
            },
        )
        leaver = owner.post(
            "/users",
            {
                "email": self.email("former.employee"),
                "password": PASSWORD,
                "first_name": "Victor",
                "last_name": "Hale",
                "role_name": "WAREHOUSE_STAFF",
            },
        )
        owner.patch(
            f"/users/{leaver['id']}/status",
            {"is_active": False, "reason": "Left the company; access revoked."},
        )

        for _, local, *_ in ROLES:
            self.s[local] = self.login(local, self.email(local))
        self.s["warehouse2"] = self.login("warehouse2", self.email("warehouse2"))
        print(f"   {len(ROLES) + 3} users (one deactivated)")
        return True

    # ------------------------------------------------------------------ 2. master data
    def master_data(self) -> None:
        step("Warehouses, locations, categories, products")
        owner = self.s["owner"]
        for code, name, controlled, city, country, locations in WAREHOUSES:
            wh = owner.post(
                "/warehouses",
                {
                    "code": code,
                    "name": name,
                    "temperature_controlled": controlled,
                    "address": "1 Demo Way",
                    "city": city,
                    "country": country,
                    "manager_id": self.s["inventory"].user["id"],
                },
            )
            self.wh[code] = wh["id"]
            for lcode, zone, tzone, capacity in locations:
                loc = owner.post(
                    f"/warehouses/{wh['id']}/locations",
                    {
                        "code": lcode,
                        "name": f"{name.split()[0]} {lcode}",
                        "zone": zone,
                        "shelf": lcode[-2:],
                        "bin": "01",
                        "temperature_zone": tzone,
                        "capacity": capacity,
                    },
                )
                self.loc[f"{code}/{lcode}"] = loc["id"]
        for name, description in CATEGORIES:
            self.cat[name] = owner.post(
                "/product-categories", {"name": name, "description": description}
            )["id"]
        for key, sku, name, generic, strength, form, uom, zone, category, reorder in PRODUCTS:
            lo, hi = TEMP[zone]
            self.prod[key] = owner.post(
                "/products",
                {
                    "sku": sku,
                    "name": name,
                    "generic_name": generic,
                    "brand_name": name.split()[0],
                    "manufacturer": "Meridian Contract Manufacturing",
                    "strength": strength,
                    "unit_of_measure": uom,
                    "dosage_form": form,
                    "storage_type": zone,
                    "min_temperature": lo,
                    "max_temperature": hi,
                    "requires_temperature_monitoring": zone != "AMBIENT_15_25C",
                    "requires_batch_tracking": True,
                    "requires_expiry_tracking": True,
                    "reorder_level": reorder,
                    "maximum_stock_level": reorder * 10,
                    "category_id": self.cat[category],
                    "description": f"{generic} {strength} {form.lower().replace('_', ' ')}",
                },
            )["id"]
        print(f"   {len(self.wh)} warehouses, {len(self.loc)} locations, {len(self.prod)} products")

    # ------------------------------------------------------------------ 3. suppliers
    def suppliers(self) -> None:
        step("Suppliers in every compliance status")
        proc, qa, comp = self.s["procurement"], self.s["qa"], self.s["compliance"]
        for key, code, name, country, status in SUPPLIERS:
            sup = proc.post(
                "/suppliers",
                {
                    "supplier_code": code,
                    "name": name,
                    "country": country,
                    "registration_number": f"REG-{code[4:]}-{TODAY.year}",
                    "contact_name": "Quality Department",
                    "email": f"quality@{code.lower()}.example.com",
                    "phone": "+44 20 7946 0000",
                    "address": f"Industrial Park, {country}",
                },
            )
            sid = self.sup[key] = sup["id"]
            if status in ("APPROVED", "SUSPENDED"):
                qa.post(f"/suppliers/{sid}/review", {"comments": "Qualification dossier received."})
                qa.post(
                    f"/suppliers/{sid}/approve",
                    {"comments": "GMP certificate and audit report verified."},
                )
            if status == "SUSPENDED":
                comp.post(
                    f"/suppliers/{sid}/suspend",
                    {
                        "reason": "Two late deliveries outside the agreed cold-chain window; pending CAPA."
                    },
                )
            if status == "UNDER_REVIEW":
                qa.post(
                    f"/suppliers/{sid}/review",
                    {"comments": "Requested updated EU GMP certificate."},
                )
            if status == "REJECTED":
                qa.post(
                    f"/suppliers/{sid}/reject",
                    {"comments": "Wholesale distribution licence could not be verified."},
                )
        print(f"   {len(SUPPLIERS)} suppliers")

    # ------------------------------------------------------------------ 4. purchase orders
    def po(
        self,
        number: str,
        supplier: str,
        lines: list[tuple[str, int, float]],
        *,
        submit: bool = True,
        approve: bool = True,
        notes: str | None = None,
    ) -> str:
        proc, mgr = self.s["procurement"], self.s["manager"]
        po = proc.post(
            "/purchase-orders",
            {
                "supplier_id": self.sup[supplier],
                "po_number": f"{number}{self.tag}",
                "currency": "USD",
                "tax": 0,
                "notes": notes,
                "order_date": (TODAY - timedelta(days=30)).isoformat(),
                "expected_delivery_date": (TODAY + timedelta(days=10)).isoformat(),
                "items": [
                    {"product_id": self.prod[p], "ordered_quantity": q, "unit_cost": c}
                    for p, q, c in lines
                ],
            },
        )
        if submit:
            proc.post(f"/purchase-orders/{po['id']}/submit")
            if approve:
                mgr.post(
                    f"/purchase-orders/{po['id']}/approve",
                    {"comments": "Budget and supplier status confirmed."},
                )
        return po["id"]

    def purchase_orders(self) -> dict[str, str]:
        step("Purchase orders in every status")
        proc, mgr = self.s["procurement"], self.s["manager"]
        pos = {
            # Stock-bearing orders (received below).
            "vaccines": self.po("PO-24001", "helix", [("mrna", 2000, 19.5), ("var", 800, 41.0)]),
            "generics": self.po(
                "PO-24002",
                "andes",
                [
                    ("amox", 8000, 0.18),
                    ("pcm", 12000, 0.03),
                    ("ibu", 400, 2.9),
                    ("cef", 600, 3.4),
                    ("ond", 500, 1.1),
                    ("nacl", 1000, 1.6),
                ],
            ),
            "biologics": self.po(
                "PO-24003", "northbridge", [("ins", 2500, 24.0), ("ada", 700, 510.0)]
            ),
            "cell": self.po("PO-24004", "cryocell", [("cart", 10, 152000.0)]),
        }
        self.po(
            "PO-24010",
            "andes",
            [("pcm", 5000, 0.03)],
            submit=False,
            notes="Draft: waiting for Q3 forecast.",
        )
        pending = self.po(
            "PO-24011",
            "northbridge",
            [("ada", 300, 505.0)],
            approve=False,
            notes="Q3 replenishment for the Dublin hub.",
        )
        rejected = self.po("PO-24012", "helix", [("var", 3000, 41.0)], approve=False)
        mgr.post(
            f"/purchase-orders/{rejected}/reject",
            {"comments": "Quantity exceeds 12 months of demand; resubmit at 1,000 vials."},
        )
        self.po(
            "PO-24013",
            "andes",
            [("cef", 1000, 3.3), ("amox", 4000, 0.18)],
            notes="Approved; awaiting shipment.",
        )
        cancelled = self.po("PO-24014", "cryocell", [("cart", 2, 150000.0)])
        proc.post(
            f"/purchase-orders/{cancelled}/cancel",
            {"reason": "Patient enrolment withdrawn; order no longer required."},
        )
        cancelled_draft = self.po("PO-24015", "northbridge", [("ins", 500, 24.0)], submit=False)
        proc.post(
            f"/purchase-orders/{cancelled_draft}/cancel", {"reason": "Duplicate of PO-24003."}
        )
        pos["pending"] = pending
        print("   draft, pending approval, approved, rejected, cancelled (+ receiving orders)")
        return pos

    # ------------------------------------------------------------------ 5. receiving
    def receive(
        self, po_id: str, product: str, location: str, qty: int, *, operator: str = "warehouse"
    ) -> dict[str, Any]:
        wh = location.split("/")[0]
        return self.s[operator].post(
            f"/purchase-orders/{po_id}/receipts",
            {
                "warehouse_id": self.wh[wh],
                "receipt_number": self.next_receipt(),
                "notes": "Delivered with temperature logger; seals intact.",
                "items": [
                    {
                        "product_id": self.prod[product],
                        "storage_location_id": self.loc[location],
                        "quantity_received": qty,
                    }
                ],
            },
        )

    def batch_details(self, number: str, expiry: date, months_old: int = 4) -> dict[str, str]:
        return {
            "batch_number": number,
            "lot_number": f"LOT-{number}",
            "manufacturing_date": (TODAY - timedelta(days=30 * months_old)).isoformat(),
            "expiry_date": expiry.isoformat(),
        }

    def stock_batch(
        self,
        key: str,
        po_id: str,
        product: str,
        location: str,
        qty: int,
        number: str,
        expiry: date,
        *,
        release: bool = True,
    ) -> None:
        """Receive -> inspect PASSED (auto-accepts) -> optionally release with an e-signature."""
        qa, admin = self.s["qa"], self.s["admin"]
        number = f"{number}{self.tag}"
        receipt = self.receive(po_id, product, location, qty)
        qa.post(
            f"/goods-receipts/{receipt['id']}/inspect",
            {
                "result": "PASSED",
                "notes": "Visual inspection, documentation and data logger OK.",
                **self.batch_details(number, expiry),
            },
        )
        self.remember(key, product, number)
        if release:
            admin.post(
                f"/batches/{self.batch[key]['id']}/release",
                {
                    "reauth_password": PASSWORD,
                    "signature_meaning": "FINAL_RELEASE",
                    "release_notes": "CoA reviewed against specification; all tests within limits.",
                },
            )

    def remember(self, key: str, product: str, number: str) -> None:
        qa = self.s["qa"]
        b = qa.items("/batches", batch_number=number, product_id=self.prod[product])[0]
        inv = qa.items("/inventory", batch_id=b["id"])
        self.batch[key] = {
            "id": b["id"],
            "number": number,
            "inventory": inv[0]["id"] if inv else None,
        }

    def receiving(self, pos: dict[str, str]) -> None:
        step("Goods receipts, inspections and batches")
        qa, admin = self.s["qa"], self.s["admin"]
        y = lambda months: TODAY + timedelta(days=30 * months)  # noqa: E731

        # Released, sellable stock.
        self.stock_batch(
            "mrna", pos["vaccines"], "mrna", "WH-RTP/U-ULT-01", 2000, "MRV24E15", y(14)
        )
        self.stock_batch("var", pos["vaccines"], "var", "WH-BOS/F-FRZ-01", 800, "VAR24F03", y(20))
        self.stock_batch("pcm", pos["generics"], "pcm", "WH-BOS/A-AMB-02", 10000, "PCM24B11", y(30))
        self.stock_batch("ibu", pos["generics"], "ibu", "WH-DUB/A-AMB-01", 250, "IBU24L08", y(9))
        self.stock_batch("cef", pos["generics"], "cef", "WH-BOS/A-AMB-01", 600, "CEF24H09", y(24))
        self.stock_batch("ond", pos["generics"], "ond", "WH-BOS/A-AMB-01", 500, "OND24J05", y(18))
        self.stock_batch(
            "ins_soon",
            pos["biologics"],
            "ins",
            "WH-BOS/C-REF-01",
            400,
            "INS24C07",
            TODAY + timedelta(days=21),
        )
        self.stock_batch("ins", pos["biologics"], "ins", "WH-BOS/C-REF-02", 1200, "INS24C19", y(16))
        self.stock_batch("ada", pos["biologics"], "ada", "WH-BOS/C-REF-02", 300, "ADA24D02", y(12))
        self.stock_batch(
            "ada_dub", pos["biologics"], "ada", "WH-DUB/C-REF-02", 200, "ADA24D05", y(12)
        )
        self.stock_batch(
            "ins_60",
            pos["biologics"],
            "ins",
            "WH-DUB/C-REF-01",
            150,
            "INS24C02",
            TODAY + timedelta(days=55),
        )

        # Awaiting QA release (PENDING): accepted but not released.
        self.stock_batch(
            "cart", pos["cell"], "cart", "WH-RTP/N-LN2-01", 6, "CART24G01", y(6), release=False
        )
        # Saline: accepted, then rejected by QA (sterility retest failed).
        self.stock_batch(
            "nacl",
            pos["generics"],
            "nacl",
            "WH-DUB/A-AMB-01",
            600,
            "SAL24K12",
            y(24),
            release=False,
        )

        # Partial acceptance: 5,200 capsules received, 200 crushed in transit.
        receipt = self.receive(pos["generics"], "amox", "WH-BOS/A-AMB-01", 5200)
        qa.post(
            f"/goods-receipts/{receipt['id']}/inspect",
            {
                "result": "CONDITIONAL",
                "notes": "Two outer cartons crushed; contents of those cartons rejected.",
            },
        )
        number = f"AMX24A01{self.tag}"
        qa.post(
            f"/goods-receipts/{receipt['id']}/accept",
            {
                **self.batch_details(number, y(26)),
                "unit_cost": 0.18,
                "accepted_quantities": [{"item_id": receipt["items"][0]["id"], "quantity": 5000}],
            },
        )
        self.remember("amox", "amox", number)
        admin.post(
            f"/batches/{self.batch['amox']['id']}/release",
            {
                "reauth_password": PASSWORD,
                "signature_meaning": "FINAL_RELEASE",
                "release_notes": "Released for the 5,000 accepted capsules.",
            },
        )

        # Failed inspection rejects the receipt.
        receipt = self.receive(pos["generics"], "pcm", "WH-BOS/A-AMB-02", 2000)
        qa.post(
            f"/goods-receipts/{receipt['id']}/inspect",
            {"result": "FAILED", "notes": "Blister packs show moisture ingress; shipment refused."},
        )
        # Rejected outright (wrong temperature on arrival).
        receipt = self.receive(
            pos["biologics"], "ins", "WH-BOS/C-REF-01", 400, operator="warehouse2"
        )
        qa.post(
            f"/goods-receipts/{receipt['id']}/reject",
            {"reason": "Data logger shows 14 °C for 6 hours in transit."},
        )
        # Inspected (conditional) and waiting for the accept decision.
        receipt = self.receive(
            pos["biologics"], "ada", "WH-BOS/C-REF-02", 100, operator="warehouse2"
        )
        qa.post(
            f"/goods-receipts/{receipt['id']}/inspect",
            {
                "result": "CONDITIONAL",
                "notes": "Awaiting supplier's replacement CoA before acceptance.",
            },
        )
        # Just arrived, not inspected yet.
        self.receive(pos["generics"], "amox", "WH-DUB/A-AMB-01", 1500, operator="warehouse2")

        # Batch quality states driven by QA / compliance e-signatures.
        qa.post(
            f"/batches/{self.batch['cef']['id']}/quarantine",
            self.signed(
                "QUARANTINE_HOLD",
                "Out-of-trend assay result at 6-month stability point; investigation QI-2026-014.",
            ),
        )
        qa.post(
            f"/batches/{self.batch['nacl']['id']}/reject",
            self.signed("REJECTION", "Sterility retest failed (USP <71>)."),
        )
        # Quarantined then released again (shows the full history on one batch).
        qa.post(
            f"/batches/{self.batch['ins']['id']}/quarantine",
            self.signed(
                "QUARANTINE_HOLD", "Precautionary hold during freezer alarm investigation."
            ),
        )
        qa.post(
            f"/batches/{self.batch['ins']['id']}/lift-quarantine",
            self.signed(
                "QUARANTINE_RELEASE", "Investigation closed: product stayed within 2-8 °C."
            ),
        )
        # Lifting a quarantine returns the batch to PENDING; QA must sign the release again.
        admin.post(
            f"/batches/{self.batch['ins']['id']}/release",
            {
                "reauth_password": PASSWORD,
                "signature_meaning": "FINAL_RELEASE",
                "release_notes": "Re-released after quarantine investigation QI-2026-011.",
            },
        )
        print(f"   {self.receipt_no} receipts, {len(self.batch)} batches")

    # ------------------------------------------------------------------ 6. stock movements
    def stock(self) -> None:
        step("Issues, returns, write-offs, adjustments")
        wh, wh2, lab, inv, mgr, qa = (
            self.s[k] for k in ("warehouse", "warehouse2", "lab", "inventory", "manager", "qa")
        )
        issues = [
            (wh, "amox", 1200, "DISPATCH", "SO-10421", "Order for St. Mary's Hospital pharmacy"),
            (wh, "amox", 600, "DISPATCH", "SO-10437", "Order for CityCare clinics"),
            (wh2, "pcm", 2500, "DISPATCH", "SO-10422", "Regional pharmacy chain replenishment"),
            (
                wh,
                "mrna",
                600,
                "BATCH_ALLOCATION",
                "CAMP-FALL-26",
                "Fall vaccination campaign allocation",
            ),
            (wh2, "ins", 300, "DISPATCH", "SO-10440", "Diabetes clinic network"),
            (wh, "ada", 40, "CLINICAL_TRIAL", "CT-ADA-207", "Site 04 resupply"),
            (wh, "var", 120, "DISPATCH", "SO-10445", "Paediatric clinics"),
            (wh, "ond", 150, "DISPATCH", "SO-10448", "Oncology day unit"),
            (lab, "mrna", 5, "QC_SAMPLE", "QC-MRV-0091", "Retained sample for potency testing"),
            (lab, "ins", 3, "QC_SAMPLE", "QC-INS-0042", "Stability pull, 6-month time point"),
        ]
        first_issue: dict[str, str] = {}
        for sess, key, qty, ref_type, ref, reason in issues:
            mv = sess.post(
                "/stock-movements/issue",
                {
                    "inventory_id": self.batch[key]["inventory"],
                    "quantity": qty,
                    "reference_type": ref_type,
                    "reason": f"{ref}: {reason}",
                    "reference_id": str(
                        uuid.uuid5(uuid.NAMESPACE_URL, f"pharmatrace-demo/{ref}{self.tag}")
                    ),
                },
            )
            first_issue.setdefault(key, mv["id"])
        wh.post(
            "/stock-movements/return",
            {
                "issue_movement_id": first_issue["amox"],
                "quantity": 100,
                "reason": "Customer over-ordered; unopened cartons returned.",
            },
        )
        wh.post(
            "/stock-movements/return",
            {
                "issue_movement_id": first_issue["ins"],
                "quantity": 20,
                "reason": "Returned within cold chain, logger verified.",
            },
        )
        inv.post(
            "/stock-movements/write-off",
            {
                "inventory_id": self.batch["pcm"]["inventory"],
                "quantity": 120,
                "category": "DAMAGE",
                "reason": "Forklift damage in aisle A, 4 cases.",
                "reauth_password": PASSWORD,
            },
        )
        inv.post(
            "/stock-movements/write-off",
            {
                "inventory_id": self.batch["var"]["inventory"],
                "quantity": 10,
                "category": "DESTRUCTION",
                "reason": "Vials dropped during picking; destroyed under SOP-WH-019.",
                "reauth_password": PASSWORD,
            },
        )

        def adjust(sess: Session, key: str, delta: int, reason: str) -> dict[str, Any]:
            cur = sess.get(f"/inventory/{self.batch[key]['inventory']}")
            return sess.post(
                "/inventory/adjustments",
                {
                    "inventory_id": self.batch[key]["inventory"],
                    "actual_quantity": float(cur["quantity_on_hand"]) + delta,
                    "reason": reason,
                },
            )

        adjust(
            wh, "pcm", -4, "Cycle count: 4 tablets short (broken blister)."
        )  # small: auto-completed
        approved = adjust(wh, "amox", -40, "Cycle count found 40 capsules fewer than system.")
        inv.post(
            f"/inventory/adjustments/{approved['id']}/approve",
            {"comments": "Recount confirmed by second operator."},
        )
        rejected = adjust(wh2, "ins", 60, "Count found extra pens.")
        inv.post(
            f"/inventory/adjustments/{rejected['id']}/reject",
            {"comments": "Recount matched the system; the extra pens belong to INS24C07."},
        )
        via_approvals = adjust(wh, "ond", -25, "Damaged ampoules found during cycle count.")
        approval = next(
            a
            for a in mgr.items("/approvals", status="PENDING")
            if a["reference_id"] == via_approvals["id"]
        )
        mgr.post(
            f"/approvals/{approval['id']}/comment",
            {"body": "Photos of the damaged trays are attached to the count sheet."},
        )
        mgr.post(
            f"/approvals/{approval['id']}/approve",
            {"comments": "Approved; damage report DR-118 filed."},
        )
        adjust(
            wh2, "mrna", -30, "Count discrepancy in freezer U-ULT-01, pending recount."
        )  # stays PENDING
        print("   10 issues, 2 returns, 2 write-offs, 5 adjustments")

    # ------------------------------------------------------------------ 7. transfers
    def transfers(self) -> None:
        step("Stock transfers in every status")
        wh, mgr = self.s["warehouse"], self.s["manager"]

        def transfer(key: str, product: str, src: str, dst: str, qty: int, notes: str) -> str:
            return wh.post(
                "/transfers",
                {
                    "product_id": self.prod[product],
                    "batch_id": self.batch[key]["id"],
                    "source_location_id": self.loc[src],
                    "destination_location_id": self.loc[dst],
                    "quantity": qty,
                    "notes": notes,
                },
            )["id"]

        done = transfer(
            "amox", "amox", "WH-BOS/A-AMB-01", "WH-DUB/A-AMB-01", 400, "EU replenishment"
        )
        mgr.post(f"/transfers/{done}/approve", {"comments": "OK"})
        wh.post(f"/transfers/{done}/start")
        wh.post(f"/transfers/{done}/complete")
        transit = transfer(
            "ins",
            "ins",
            "WH-BOS/C-REF-02",
            "WH-DUB/C-REF-01",
            100,
            "Reefer truck TR-22, validated shipper",
        )
        mgr.post(f"/transfers/{transit}/approve", {"comments": "Cold-chain shipper validated."})
        wh.post(f"/transfers/{transit}/start")
        approved = transfer(
            "pcm",
            "pcm",
            "WH-BOS/A-AMB-02",
            "WH-DUB/A-AMB-01",
            500,
            "Scheduled for next consolidation run",
        )
        mgr.post(f"/transfers/{approved}/approve", {"comments": "Approved"})
        transfer(
            "mrna",
            "mrna",
            "WH-RTP/U-ULT-01",
            "WH-RTP/U-ULT-02",
            200,
            "Rebalance freezer load before defrost",
        )
        cancelled = transfer(
            "var", "var", "WH-BOS/F-FRZ-01", "WH-BOS/F-FRZ-02", 50, "Consolidation"
        )
        wh.post(
            f"/transfers/{cancelled}/cancel",
            {"reason": "Destination freezer booked for maintenance."},
        )
        print("   completed, in transit, approved, pending, cancelled")

    # ------------------------------------------------------------------ 8. recall
    def recall(self) -> None:
        step("Recall")
        self.s["compliance"].post(
            f"/batches/{self.batch['ond']['id']}/recall",
            self.signed(
                "RECALL", "Manufacturer field alert FA-2026-031: particulate matter in ampoules."
            ),
        )
        print("   ondansetron batch recalled after distribution")

    # ------------------------------------------------------------------ 9. cold chain
    def cold_chain(self) -> None:
        step("Temperature devices, readings and excursions")
        wh, comp, qa = self.s["warehouse"], self.s["compliance"], self.s["qa"]
        devices = {
            "WH-BOS/C-REF-01": 5.0,
            "WH-BOS/C-REF-02": 4.6,
            "WH-BOS/F-FRZ-01": -19.5,
            "WH-BOS/A-AMB-01": 20.5,
            "WH-RTP/U-ULT-01": -78.0,
            "WH-RTP/N-LN2-01": -185.0,
            "WH-RTP/C-REF-03": 5.0,
            "WH-RTP/C-REF-04": 4.5,
            "WH-BOS/F-FRZ-02": -20.0,
            "WH-DUB/C-REF-02": 4.8,
            "WH-DUB/C-REF-01": 5.2,
        }
        keys: dict[str, tuple[str, str]] = {}
        for loc, _ in devices.items():
            wcode, lcode = loc.split("/")
            ident = f"TL-{wcode[3:]}-{lcode}{self.tag}"
            secret = f"ptd_demo_{uuid.uuid4().hex}"
            zone = next(
                z
                for c, *_r, locs in WAREHOUSES
                if c == wcode
                for lc, _, z, _ in locs
                if lc == lcode
            )
            lo, hi = TEMP[zone]
            wh.post(
                "/temperature/devices",
                {
                    "storage_location_id": self.loc[loc],
                    "device_identifier": ident,
                    "name": f"Data logger {wcode} {lcode}",
                    "api_key": secret,
                    "min_temperature": lo,
                    "max_temperature": hi,
                },
            )
            keys[loc] = (ident, secret)

        def ingest(loc: str, temp: float, at: datetime) -> None:
            ident, secret = keys[loc]
            Session(self.http, ident).post(
                "/temperature/ingest",
                {
                    "device_identifier": ident,
                    "temperature": round(temp, 2),
                    "unit": "C",
                    "timestamp": at.isoformat(),
                },
                headers={"X-Device-API-Key": secret},
            )

        # 24 hours of hourly readings with a small wave, ending now.
        start = NOW - timedelta(hours=24)
        for loc, base in devices.items():
            if loc in ("WH-RTP/C-REF-03", "WH-RTP/C-REF-04", "WH-BOS/F-FRZ-02", "WH-DUB/C-REF-02"):
                continue
            for h in range(25):
                wobble = ((h * 7) % 5 - 2) * (0.3 if abs(base) < 30 else 1.0)
                ingest(loc, base + wobble, start + timedelta(hours=h))

        def episode(
            loc: str, base: float, peak: list[float], begin: datetime, *, recover: bool = True
        ) -> None:
            for i in range(4):
                ingest(loc, base, begin + timedelta(minutes=15 * i))
            t = begin + timedelta(minutes=60)
            for value in peak:
                ingest(loc, value, t)
                t += timedelta(minutes=10)
            if recover:
                for i in range(4):
                    ingest(loc, base, t + timedelta(minutes=15 * i))

        def excursion_at(loc: str) -> dict[str, Any]:
            return comp.items("/temperature/excursions", location_id=self.loc[loc])[0]

        # CLOSED: fridge door left open 40 minutes three days ago; investigated, resolved, verified.
        episode("WH-RTP/C-REF-03", 5.0, [8.6, 9.4, 9.8, 9.1, 8.4], NOW - timedelta(days=3))
        ex = excursion_at("WH-RTP/C-REF-03")
        comp.post(
            f"/temperature/excursions/{ex['id']}/investigate",
            {"notes": "Door alarm log shows door ajar 14:02-14:41; staff retrained."},
        )
        comp.post(
            f"/temperature/excursions/{ex['id']}/resolve",
            {
                "resolution": "Location was empty; no product affected.",
                "product_impact": "NO_IMPACT",
            },
        )
        qa.post(f"/temperature/excursions/{ex['id']}/close")
        # RESOLVED: compressor fault, product kept in quarantine pending stability data.
        episode("WH-RTP/C-REF-04", 4.5, [9.2, 10.4, 11.0, 10.1], NOW - timedelta(days=2))
        ex = excursion_at("WH-RTP/C-REF-04")
        comp.post(
            f"/temperature/excursions/{ex['id']}/investigate",
            {"notes": "Compressor relay failure; unit repaired by vendor (WO-5521)."},
        )
        comp.post(
            f"/temperature/excursions/{ex['id']}/resolve",
            {
                "resolution": "Relay replaced; affected stock held pending stability assessment.",
                "product_impact": "QUARANTINE_MAINTAINED",
            },
        )
        # INVESTIGATING: short freezer warm-up during defrost.
        episode("WH-BOS/F-FRZ-02", -20.0, [-13.2, -12.6], NOW - timedelta(days=1))
        ex = excursion_at("WH-BOS/F-FRZ-02")
        comp.post(
            f"/temperature/excursions/{ex['id']}/investigate",
            {"notes": "Checking whether the defrost cycle was triggered manually."},
        )
        # OPEN + CRITICAL, still ongoing: auto-quarantines the Adalimumab batch and opens an incident.
        episode(
            "WH-DUB/C-REF-02", 4.8, [9.5, 12.4, 14.1], NOW - timedelta(minutes=95), recover=False
        )

        wh.post(
            "/temperature/records",
            {
                "storage_location_id": self.loc["WH-DUB/A-AMB-01"],
                "temperature": 71.2,
                "unit": "F",
                "notes": "Manual check with calibrated probe (data logger being replaced).",
            },
        )
        print(
            f"   {len(keys)} devices, ~{25 * 7 + 40} readings, excursions OPEN / INVESTIGATING / RESOLVED / CLOSED"
        )

    # ------------------------------------------------------------------ 10. compliance
    def compliance(self) -> None:
        step("Compliance incidents and rules")
        comp, qa = self.s["compliance"], self.s["qa"]
        qa_id = qa.user["id"]

        def incident(itype: str, sev: str, ref_type: str, ref_id: str, text: str) -> str:
            return comp.post(
                "/compliance/incidents",
                {
                    "incident_type": itype,
                    "severity": sev,
                    "reference_type": ref_type,
                    "reference_id": ref_id,
                    "description": text,
                },
            )["id"]

        incident(
            "INVENTORY_MISMATCH",
            "MEDIUM",
            "BATCH",
            self.batch["mrna"]["id"],
            "Repeated count differences in freezer U-ULT-01 over three cycle counts.",
        )
        assigned = incident(
            "MISSING_DOCUMENTATION",
            "HIGH",
            "BATCH",
            self.batch["cart"]["id"],
            "Chain-of-identity form missing for CAR-T batch; release blocked until received.",
        )
        comp.post(
            f"/compliance/incidents/{assigned}/assign",
            {"assigned_to": qa_id, "comments": "Please obtain the form from the apheresis centre."},
        )
        resolved = incident(
            "UNAPPROVED_SUPPLIER",
            "HIGH",
            "SUPPLIER",
            self.sup["rapid"],
            "Quote received from a supplier whose licence could not be verified.",
        )
        comp.post(
            f"/compliance/incidents/{resolved}/resolve",
            {
                "resolution_notes": "Supplier rejected; procurement reminded of the approved supplier list."
            },
        )
        closed = incident(
            "BATCH_ISSUE",
            "CRITICAL",
            "BATCH",
            self.batch["ond"]["id"],
            "Particulate matter reported by the manufacturer; batch recalled.",
        )
        comp.post(
            f"/compliance/incidents/{closed}/resolve",
            {
                "resolution_notes": "All 150 dispatched ampoules retrieved; recall effectiveness check complete."
            },
        )
        qa.post(f"/compliance/incidents/{closed}/close")
        incident(
            "DATA_INTEGRITY",
            "LOW",
            "BATCH",
            self.batch["pcm"]["id"],
            "Printed count sheet used instead of the scanner on one shift.",
        )

        rules = [
            (
                "Cold-chain threshold",
                "TEMPERATURE_THRESHOLD",
                {"tolerance_minutes": 15, "critical_delta_c": 5},
                "CRITICAL",
                True,
            ),
            (
                "Expiry early warning",
                "EXPIRY_WINDOW",
                {"warning_days": [90, 60, 30, 7]},
                "MEDIUM",
                True,
            ),
            (
                "Large adjustment approval",
                "ADJUSTMENT_LIMIT",
                {"max_units_without_approval": 10},
                "HIGH",
                True,
            ),
            (
                "Approved suppliers only",
                "SUPPLIER_VERIFICATION",
                {"require_status": "APPROVED"},
                "HIGH",
                True,
            ),
            ("Low stock alert", "LOW_STOCK", {"use_product_reorder_level": True}, "LOW", True),
            (
                "Block transfers of quarantined stock",
                "QUARANTINE_TRANSFER_BLOCK",
                {"statuses": ["QUARANTINED", "RECALLED", "REJECTED", "EXPIRED", "PENDING"]},
                "CRITICAL",
                True,
            ),
        ]
        for name, rtype, cfg, sev, enabled in rules:
            comp.post(
                "/compliance/rules",
                {
                    "name": name,
                    "description": RULE_DESCRIPTIONS[name],
                    "rule_type": rtype,
                    "configuration": cfg,
                    "severity": sev,
                    "enabled": enabled,
                },
            )
        print(
            "   5 manual incidents (OPEN / ASSIGNED / RESOLVED / CLOSED) + automatic cold-chain incidents, 6 rules"
        )

    # ------------------------------------------------------------------ 11. approvals, keys, exports
    def extras(self) -> None:
        step("Approval comments, API keys, report exports")
        mgr, proc, owner = self.s["manager"], self.s["procurement"], self.s["owner"]
        pending = [
            a
            for a in mgr.items("/approvals", status="PENDING")
            if a["request_type"] == "PURCHASE_ORDER"
        ]
        for a in pending:
            mgr.post(
                f"/approvals/{a['id']}/comment",
                {"body": "Can we split delivery across two months to reduce cold storage load?"},
            )
            proc.post(
                f"/approvals/{a['id']}/comment",
                {"body": "Supplier confirmed split delivery at no extra cost."},
            )

        owner.post(
            "/api-keys",
            {
                "name": "ERP integration (read-only)",
                "permissions": ["inventory.read", "product.read", "batch.read"],
                "expires_in_days": 365,
            },
        )
        owner.post(
            "/api-keys",
            {"name": "BI dashboard", "permissions": ["report.read"], "expires_in_days": None},
        )
        old = owner.post(
            "/api-keys",
            {"name": "Legacy WMS bridge", "permissions": ["inventory.read"], "expires_in_days": 30},
        )
        owner.delete(f"/api-keys/{old['id']}")

        inv, comp = self.s["inventory"], self.s["compliance"]
        inv.post("/reports/export", {"report_type": "INVENTORY", "format": "XLSX"})
        inv.post("/reports/export", {"report_type": "EXPIRY", "format": "CSV"})
        inv.post(
            "/reports/export",
            {
                "report_type": "STOCK_MOVEMENTS",
                "format": "CSV",
                "date_from": (TODAY - timedelta(days=30)).isoformat(),
                "date_to": TODAY.isoformat(),
            },
        )
        comp.post("/reports/export", {"report_type": "TEMPERATURE", "format": "XLSX"})
        comp.post("/reports/compliance/export", {"format": "CSV"})
        comp.post("/reports/audit/export", {"format": "CSV"})
        print("   approval threads, 3 API keys (1 revoked), 6 export jobs")

    # ------------------------------------------------------------------ 12. time travel
    def backdate_deliveries(self) -> None:
        step("Deliveries dated a week back (so batches have temperature history)")
        try:
            from app.core import database as db_module
        except Exception as exc:  # noqa: BLE001
            print(f"   skipped: backend package not importable ({exc})")
            return

        async def run() -> int:
            factory = db_module.worker_sessionmaker()
            async with factory() as session:
                moved = await backdate_deliveries(session, self.org_id)
                await session.commit()
                return moved

        try:
            print(f"   {asyncio.run(run())} receipts, batches and stock rows moved back 7 days")
        except Exception as exc:  # noqa: BLE001
            print(f"   skipped: could not reach the database ({exc})")

    def expire_one_batch(self) -> None:
        step("Expired batch (demo time travel + normal expiry sweep)")
        try:
            from sqlalchemy import text

            from app.core import database as db_module
            from app.workers.monitoring_tasks import sweep_expiring_batches_async
        except Exception as exc:  # noqa: BLE001
            print(
                f"   skipped: backend package not importable ({exc}); run from backend/ with the venv"
            )
            return

        async def run() -> dict[str, int]:
            factory = db_module.worker_sessionmaker()
            async with factory() as session:
                await session.execute(
                    text(
                        "UPDATE batches SET expiry_date = :d, manufacturing_date = :m WHERE id = :id"
                    ),
                    {
                        "d": TODAY - timedelta(days=3),
                        "m": TODAY - timedelta(days=760),
                        "id": self.batch["ibu"]["id"],
                    },
                )
                await session.commit()
            return await sweep_expiring_batches_async(factory)

        try:
            result = asyncio.run(run())
            print(f"   ibuprofen batch expired; sweep: {result}")
        except Exception as exc:  # noqa: BLE001
            print(f"   skipped: could not reach the database ({exc})")

    # ------------------------------------------------------------------ run
    def run(self) -> None:
        if self.tenant():
            self.master_data()
            self.suppliers()
            pos = self.purchase_orders()
            self.receiving(pos)
            self.stock()
            self.transfers()
            self.recall()
            self.cold_chain()
            self.compliance()
            self.extras()
            if self.time_travel:
                self.backdate_deliveries()
                self.expire_one_batch()
        self.summary()

    def summary(self) -> None:
        print("\nDemo logins (password for every account: " + PASSWORD + ")")
        print(f"   {'owner':<16} {self.email('owner'):<40} OWNER")
        for role, local, *_ in ROLES:
            print(f"   {local:<16} {self.email(local):<40} {role}")
        print(f"   {'warehouse2':<16} {self.email('warehouse2'):<40} WAREHOUSE_STAFF")
        print(
            f"   {'former.employee':<16} {self.email('former.employee'):<40} WAREHOUSE_STAFF (deactivated)"
        )
        print("\nWeb console: http://localhost:3001")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--api", default="http://localhost:8000", help="API base URL (default: %(default)s)"
    )
    parser.add_argument(
        "--org-suffix", default="", help="create a separate demo tenant, e.g. --org-suffix 2"
    )
    parser.add_argument(
        "--skip-time-travel",
        action="store_true",
        help="do not backdate a batch to show the EXPIRED state",
    )
    args = parser.parse_args()
    try:
        Seeder(args.api, args.org_suffix, not args.skip_time_travel).run()
    except SeedError as exc:
        print(f"\nSeed failed: {exc}", file=sys.stderr)
        return 1
    except httpx.ConnectError:
        print(
            f"\nCannot reach the API at {args.api}. Is the stack running (docker compose up -d)?",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
