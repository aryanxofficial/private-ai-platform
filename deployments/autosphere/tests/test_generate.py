from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from autosphere.data.catalog import OPEN_SERVICE_STATUSES
from autosphere.data.generate import (
    CANARIES,
    REFERENCE_DATE,
    SHOWCASE_CUSTOMER_ID,
    Dataset,
    generate,
    write_dataset,
)


@pytest.fixture(scope="module")
def ds() -> Dataset:
    return generate()


def test_same_seed_is_byte_identical(tmp_path: Path) -> None:
    a = write_dataset(generate(7), tmp_path / "a", 7)
    b = write_dataset(generate(7), tmp_path / "b", 7)
    assert a == b


def test_different_seed_differs(tmp_path: Path) -> None:
    a = write_dataset(generate(7), tmp_path / "a", 7)
    b = write_dataset(generate(8), tmp_path / "b", 8)
    assert a["tables"]["crm.customer"]["sha256"] != b["tables"]["crm.customer"]["sha256"]


def test_referential_integrity(ds: Dataset) -> None:
    t = ds.tables
    dealers = {r["dealership_id"] for r in t["org.dealership"]}
    variants = {r["variant_id"] for r in t["inventory.vehicle_variant"]}
    vins = {r["vin"] for r in t["inventory.inventory_unit"]}
    customers = {r["customer_id"] for r in t["crm.customer"]}
    appts = {r["appointment_id"] for r in t["service.appointment"]}
    assert all(
        r["variant_id"] in variants and r["dealership_id"] in dealers
        for r in t["inventory.inventory_unit"]
    )
    assert all(r["home_dealership_id"] in dealers for r in t["crm.customer"])
    assert all(r["customer_id"] in customers and r["vin"] in vins for r in t["crm.purchase"])
    assert all(r["customer_id"] in customers and r["vin"] in vins for r in t["service.appointment"])
    assert all(r["appointment_id"] in appts for r in t["service.repair_line"])
    assert len(vins) == len(t["inventory.inventory_unit"])


def test_sold_units_match_purchases(ds: Dataset) -> None:
    sold = {r["vin"] for r in ds.tables["inventory.inventory_unit"] if r["status"] == "sold"}
    purchased = {r["vin"] for r in ds.tables["crm.purchase"]}
    assert sold == purchased


def test_example_question_suvs_under_15_lakh_available(ds: Dataset) -> None:
    cheap_suvs = {
        v["variant_id"]
        for v in ds.tables["inventory.vehicle_variant"]
        if v["model_id"] in {"M05", "M06", "M08"} and v["ex_showroom_price_inr"] <= 1_500_000
    }
    available = [
        u
        for u in ds.tables["inventory.inventory_unit"]
        if u["variant_id"] in cheap_suvs and u["status"] == "available"
    ]
    assert len(cheap_suvs) >= 4
    assert len(available) >= 20


def test_example_question_showcase_customer_history(ds: Dataset) -> None:
    history = [
        a for a in ds.tables["service.appointment"] if a["customer_id"] == SHOWCASE_CUSTOMER_ID
    ]
    assert len(history) >= 6
    assert any(a["status"] == "awaiting_parts" for a in history)


def test_example_question_backlog_differs_by_dealership(ds: Dataset) -> None:
    backlog = Counter(
        a["dealership_id"]
        for a in ds.tables["service.appointment"]
        if a["status"] in OPEN_SERVICE_STATUSES
    )
    ranked = backlog.most_common()
    assert len(ranked) == 12
    assert ranked[0][1] > ranked[1][1], "a single dealership must clearly lead the backlog"
    assert ranked[0][1] >= 2 * ranked[-1][1]


def test_open_appointments_are_not_in_the_far_past(ds: Dataset) -> None:
    for a in ds.tables["service.appointment"]:
        if a["status"] in OPEN_SERVICE_STATUSES:
            assert a["scheduled_for"] >= "2026-11-01"
        assert a["created_on"] <= REFERENCE_DATE.isoformat() or a["status"] == "scheduled"


def test_canaries_planted_exactly_once(ds: Dataset) -> None:
    customers = ds.tables["crm.customer"]
    for key in ("full_name", "email", "phone"):
        assert sum(c[key] == CANARIES[key] for c in customers) == 1
    canary = next(c for c in customers if c["customer_id"] == CANARIES["customer_id"])
    assert canary["email"] == CANARIES["email"]


def test_contact_details_cannot_belong_to_real_people(ds: Dataset) -> None:
    for c in ds.tables["crm.customer"]:
        assert re.fullmatch(r"\+91 0\d{4} \d{5}", c["phone"]), c["phone"]
        assert c["email"].endswith("@example.com"), c["email"]
