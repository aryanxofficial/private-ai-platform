"""Static reference data for AutoSphere Motors. Every name here is fictional."""

from __future__ import annotations

from dataclasses import dataclass

# (dealership_id, name, city, state, region, open-service-backlog weight)
DEALERSHIPS: tuple[tuple[str, str, str, str, str, float], ...] = (
    ("D01", "AutoSphere Andheri", "Mumbai", "Maharashtra", "West", 1.2),
    ("D02", "AutoSphere Baner", "Pune", "Maharashtra", "West", 0.8),
    ("D03", "AutoSphere Whitefield", "Bengaluru", "Karnataka", "South", 2.2),
    ("D04", "AutoSphere Guindy", "Chennai", "Tamil Nadu", "South", 1.0),
    ("D05", "AutoSphere Gachibowli", "Hyderabad", "Telangana", "South", 1.1),
    ("D06", "AutoSphere Saket", "Delhi", "Delhi", "North", 1.9),
    ("D07", "AutoSphere Cyber City", "Gurugram", "Haryana", "North", 0.9),
    ("D08", "AutoSphere Malviya Nagar", "Jaipur", "Rajasthan", "North", 0.6),
    ("D09", "AutoSphere Salt Lake", "Kolkata", "West Bengal", "East", 1.0),
    ("D10", "AutoSphere Patia", "Bhubaneswar", "Odisha", "East", 0.5),
    ("D11", "AutoSphere Prahlad Nagar", "Ahmedabad", "Gujarat", "West", 0.7),
    ("D12", "AutoSphere Edappally", "Kochi", "Kerala", "South", 0.6),
)


@dataclass(frozen=True, slots=True)
class ModelSpec:
    model_id: str
    name: str
    body_type: str
    segment: str
    launch_year: int
    fuels: tuple[str, ...]
    price_min_inr: int
    price_max_inr: int
    seating: int


MODELS: tuple[ModelSpec, ...] = (
    ModelSpec("M01", "Orbit", "Hatchback", "Entry", 2019, ("Petrol", "CNG"), 560_000, 820_000, 5),
    ModelSpec("M02", "Pulse", "Hatchback", "Premium", 2021, ("Petrol",), 690_000, 980_000, 5),
    ModelSpec(
        "M03", "Lumen", "Sedan", "Compact", 2018, ("Petrol", "Diesel"), 880_000, 1_290_000, 5
    ),
    ModelSpec(
        "M04", "Halo", "Sedan", "Mid-size", 2020, ("Petrol", "Hybrid"), 1_180_000, 1_690_000, 5
    ),
    ModelSpec("M05", "Ridge", "SUV", "Compact", 2019, ("Petrol", "Diesel"), 790_000, 1_420_000, 5),
    ModelSpec(
        "M06", "Summit", "SUV", "Mid-size", 2020, ("Diesel", "Hybrid"), 1_340_000, 2_180_000, 5
    ),
    ModelSpec("M07", "Cascade", "SUV", "Full-size", 2022, ("Diesel",), 2_550_000, 3_790_000, 7),
    ModelSpec("M08", "Nimbus EV", "SUV", "Compact", 2023, ("EV",), 1_420_000, 1_990_000, 5),
    ModelSpec(
        "M09",
        "Caravel",
        "MUV",
        "Family",
        2019,
        ("Petrol", "Diesel", "CNG"),
        1_090_000,
        1_880_000,
        7,
    ),
    ModelSpec("M10", "Forge", "Pickup", "Utility", 2021, ("Diesel",), 1_590_000, 2_390_000, 5),
)

TRIMS: tuple[str, ...] = ("Core", "Plus", "Prime", "Signature")
COLOURS: tuple[str, ...] = (
    "Glacier White",
    "Graphite Grey",
    "Midnight Black",
    "Monsoon Blue",
    "Saffron Red",
    "Desert Bronze",
)
SEGMENTS: tuple[str, ...] = ("Retail", "Retail", "Retail", "Fleet", "Corporate")
LEAD_STAGES: tuple[str, ...] = ("new", "contacted", "test_drive", "negotiation", "won", "lost")
LEAD_SOURCES: tuple[str, ...] = ("walk_in", "website", "referral", "phone", "event")

# Open (not yet completed) service states. "Backlog" = any of these.
OPEN_SERVICE_STATUSES: tuple[str, ...] = ("pending", "scheduled", "in_progress", "awaiting_parts")
SERVICE_TYPES: tuple[str, ...] = (
    "periodic_service",
    "repair",
    "warranty_repair",
    "inspection",
    "accident_repair",
)

# (description, part_number or "", labour_hours, base cost INR)
REPAIR_CATALOG: tuple[tuple[str, str, float, int], ...] = (
    ("Engine oil and filter change", "ASP-OF-1101", 0.8, 3_200),
    ("Air filter replacement", "ASP-AF-1204", 0.3, 1_100),
    ("Brake pad replacement (front)", "ASP-BP-2210", 1.5, 4_800),
    ("Wheel alignment and balancing", "", 1.0, 1_600),
    ("AC service and gas top-up", "ASP-AC-3302", 1.2, 3_900),
    ("Battery replacement", "ASP-BT-4101", 0.5, 7_400),
    ("Clutch plate overhaul", "ASP-CL-5120", 4.0, 14_500),
    ("Infotainment software update", "", 0.5, 0),
    ("Tyre replacement (pair)", "ASP-TY-6002", 0.8, 11_800),
    ("Suspension bush replacement", "ASP-SB-7010", 2.5, 6_300),
    ("Coolant flush", "ASP-CF-1150", 0.7, 2_100),
    ("Front bumper repair and paint", "ASP-BM-8001", 6.0, 18_900),
)
