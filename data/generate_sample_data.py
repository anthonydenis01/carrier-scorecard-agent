#!/usr/bin/env python3
"""Generates synthetic shipments.csv with realistic carrier performance patterns.

Shipments are organized by TRADE LANE (region → region), not port pairs.
Real shippers load from many POLs on the same trade lane — Asia → US West
Coast cargo might sail from Singapore, Shanghai, Ningbo, Busan, or Yantian
depending on the carrier's service string — so comparing carriers at the
port-pair level fragments the data and misleads procurement. The lane is
the unit of decision; the POL is an implementation detail of each carrier's
network.

All data is fabricated for demo purposes.
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(11)

OUT_DIR = Path(__file__).parent

# Trade lanes with their port pools. Same lane, many POL/POD combinations —
# exactly how real BCO volume looks.
TRADE_LANES = {
    "Asia → US West Coast": {
        "origins": ["Singapore", "Shanghai", "Ningbo", "Busan", "Yantian"],
        "destinations": ["Los Angeles", "Long Beach", "Oakland"],
        "base_transit": 15,
    },
    "India → US West Coast": {
        "origins": ["Nhava Sheva", "Mundra"],
        "destinations": ["Los Angeles", "Long Beach"],
        "base_transit": 24,
    },
    "Europe → US East Coast": {
        "origins": ["Rotterdam", "Antwerp", "Hamburg"],
        "destinations": ["New York", "Savannah", "Norfolk"],
        "base_transit": 12,
    },
    "South America → US Gulf": {
        "origins": ["Santos", "Cartagena"],
        "destinations": ["Houston", "New Orleans"],
        "base_transit": 11,
    },
    "Asia → US East Coast": {
        "origins": ["Shanghai", "Ningbo", "Singapore"],
        "destinations": ["New York", "Savannah"],
        "base_transit": 26,
    },
}

# Per-POL transit offsets (a Ningbo sailing is a day faster to USWC than a
# Singapore one, etc.) — noise that port-pair comparison would mistake for
# carrier performance, but lane-level aggregation absorbs correctly.
PORT_OFFSETS = {
    "Singapore": 1, "Shanghai": 0, "Ningbo": -1, "Busan": 0, "Yantian": 0,
    "Nhava Sheva": 0, "Mundra": 1,
    "Rotterdam": 0, "Antwerp": 0, "Hamburg": 1,
    "Santos": 0, "Cartagena": -2,
}

# Carrier profiles: on-time probability, base cost/TEU, transit bias, and a
# trade lane each carrier is unusually weak on.
CARRIER_PROFILES = {
    "Maersk":      {"on_time_p": 0.93, "cost_teu": 2300, "transit_bias": 0, "weak_lane": None},
    "CMA CGM":     {"on_time_p": 0.88, "cost_teu": 2260, "transit_bias": 1, "weak_lane": None},
    "Cosco":       {"on_time_p": 0.75, "cost_teu": 2400, "transit_bias": 2, "weak_lane": "Asia → US West Coast"},
    "MSC":         {"on_time_p": 0.90, "cost_teu": 2280, "transit_bias": 0, "weak_lane": None},
    "Hapag-Lloyd": {"on_time_p": 0.86, "cost_teu": 2350, "transit_bias": 1, "weak_lane": None},
    "ONE":         {"on_time_p": 0.80, "cost_teu": 2500, "transit_bias": 2, "weak_lane": "Asia → US East Coast"},
    "Evergreen":   {"on_time_p": 0.84, "cost_teu": 2250, "transit_bias": 1, "weak_lane": None},
    "Yang Ming":   {"on_time_p": 0.78, "cost_teu": 2200, "transit_bias": 3, "weak_lane": "India → US West Coast"},
}

N_SHIPMENTS = 520


def random_date(start: date, end: date) -> date:
    delta = (end - start).days
    return start + timedelta(days=random.randint(0, delta))


def main() -> None:
    start, end = date(2024, 12, 1), date(2026, 1, 15)
    rows = []

    lane_names = list(TRADE_LANES)

    for i in range(1, N_SHIPMENTS + 1):
        carrier = random.choice(list(CARRIER_PROFILES))
        profile = CARRIER_PROFILES[carrier]
        lane_name = random.choice(lane_names)
        lane = TRADE_LANES[lane_name]

        origin = random.choice(lane["origins"])
        destination = random.choice(lane["destinations"])
        base_transit = lane["base_transit"] + PORT_OFFSETS.get(origin, 0)

        bias = profile["transit_bias"]
        if profile["weak_lane"] == lane_name:
            bias += random.randint(2, 4)

        ship_date = random_date(start, end)
        peak_season = ship_date.month in (11, 12, 1)
        seasonal_bump = random.randint(0, 2) if peak_season else 0

        noise = random.randint(-1, 1)
        transit_days = max(base_transit + bias + seasonal_bump + noise, base_transit - 1)

        on_time_p = profile["on_time_p"] - (0.1 if peak_season else 0) - (0.15 if profile["weak_lane"] == lane_name else 0)
        on_time = random.random() < max(on_time_p, 0.35)
        if not on_time:
            transit_days += random.randint(2, 6)

        delivered_date = ship_date + timedelta(days=transit_days)
        expected_delivery_date = ship_date + timedelta(days=base_transit)

        teu_count = random.choice([1, 1, 1, 2, 2, 4])
        cost_per_teu = profile["cost_teu"] * random.uniform(0.96, 1.06)
        cost = round(cost_per_teu * teu_count, 2)

        rows.append(
            {
                "shipment_id": f"SHP{i:04d}",
                "carrier": carrier,
                "origin_port": origin,
                "destination_port": destination,
                "ship_date": str(ship_date),
                "delivered_date": str(delivered_date),
                "expected_delivery_date": str(expected_delivery_date),
                "cost": cost,
                "teu_count": teu_count,
                "on_time": "yes" if on_time else "no",
            }
        )

    rows.sort(key=lambda r: r["ship_date"])
    with (OUT_DIR / "shipments.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"Generated {len(rows)} shipments across {len(CARRIER_PROFILES)} carriers, {len(TRADE_LANES)} trade lanes.")


if __name__ == "__main__":
    main()
