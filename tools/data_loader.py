"""Data loading utilities for the Carrier Scorecard Intelligence Agent.

The loader validates structure before returning: required columns must be
present, the file must be non-empty, and numeric/date fields must parse.
Failures raise DataValidationError naming the file and the offending
row/column, so a user running their own messy TMS export gets a fixable
message instead of a raw traceback.
"""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Any


class DataValidationError(Exception):
    """Raised when an input CSV is missing, empty, or malformed.

    A distinct type (not a bare ValueError) so callers can catch data
    problems separately from programming errors.
    """


REQUIRED_COLUMNS = [
    "shipment_id", "carrier", "origin_port", "destination_port",
    "ship_date", "delivered_date", "expected_delivery_date",
    "cost", "teu_count", "on_time",
]

# Port → region mapping used to roll shipments up to TRADE LANES.
#
# Why lanes are region → region and not port → port: large shippers load
# the same trade-lane volume from many POLs — an Asia → US West Coast
# program might sail from Singapore, Shanghai, Ningbo, Busan, or Yantian
# depending on each carrier's service string. Comparing carriers at the
# port-pair level fragments the sample (a carrier looks "missing" from a
# lane it serves via a different POL) and mistakes network design for
# performance. The trade lane is the unit of procurement decision; the
# POL is an implementation detail of the carrier's network.
#
# Extend this mapping for your own port set — unmapped ports fall back to
# their own name as a region, so nothing breaks on unknown data; they
# simply group at port granularity until mapped.
PORT_REGIONS = {
    # Asia
    "Singapore": "Asia", "Shanghai": "Asia", "Ningbo": "Asia",
    "Busan": "Asia", "Yantian": "Asia", "Qingdao": "Asia", "Kaohsiung": "Asia",
    # India
    "Nhava Sheva": "India", "Mundra": "India", "Chennai": "India",
    # Europe
    "Rotterdam": "Europe", "Antwerp": "Europe", "Hamburg": "Europe",
    "Le Havre": "Europe", "Valencia": "Europe",
    # South America
    "Santos": "South America", "Cartagena": "South America",
    "Buenaventura": "South America", "Callao": "South America",
    # US West Coast
    "Los Angeles": "US West Coast", "Long Beach": "US West Coast",
    "Oakland": "US West Coast", "Seattle": "US West Coast", "Tacoma": "US West Coast",
    # US East Coast
    "New York": "US East Coast", "Savannah": "US East Coast",
    "Norfolk": "US East Coast", "Charleston": "US East Coast", "Miami": "US East Coast",
    # US Gulf
    "Houston": "US Gulf", "New Orleans": "US Gulf", "Mobile": "US Gulf",
}


def port_region(port: str) -> str:
    """Map a port to its trade region, falling back to the port name itself
    so unmapped ports group at port granularity instead of crashing."""
    return PORT_REGIONS.get(port, port)


def _parse_number(value: Any, file_path: str, row_num: int, column: str, cast: type) -> Any:
    try:
        return cast(value)
    except (TypeError, ValueError):
        raise DataValidationError(
            f"{file_path}, row {row_num}: column '{column}' has non-numeric value "
            f"{value!r} (expected {cast.__name__})."
        ) from None


def _parse_date(value: Any, file_path: str, row_num: int, column: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise DataValidationError(
            f"{file_path}, row {row_num}: column '{column}' has invalid date "
            f"{value!r} (expected YYYY-MM-DD)."
        ) from None


def load_shipments(file_path: str) -> list[dict[str, Any]]:
    """Load shipment history with derived fields (lane, transit days).

    Expected columns: shipment_id, carrier, origin_port, destination_port,
    ship_date, delivered_date, expected_delivery_date, cost, teu_count, on_time
    """
    path = Path(file_path)
    if not path.exists():
        raise DataValidationError(f"Data file not found: {file_path}")

    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise DataValidationError(f"{file_path} is empty (no header row found).")

        fieldnames = [name.strip() for name in reader.fieldnames]
        missing = [c for c in REQUIRED_COLUMNS if c not in fieldnames]
        if missing:
            raise DataValidationError(
                f"{file_path} is missing required column(s): {', '.join(missing)}. "
                f"Expected columns: {', '.join(REQUIRED_COLUMNS)}."
            )
        raw_rows = [
            {k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items()}
            for row in reader
        ]

    if not raw_rows:
        raise DataValidationError(f"{file_path} has a header but no data rows.")

    rows = []
    for i, row in enumerate(raw_rows, start=1):
        row["cost"] = _parse_number(row["cost"], file_path, i, "cost", float)
        row["teu_count"] = _parse_number(row["teu_count"], file_path, i, "teu_count", int)
        row["on_time"] = str(row["on_time"]).strip().lower() in ("yes", "true", "1")
        row["_delivered"] = _parse_date(row["delivered_date"], file_path, i, "delivered_date")
        row["_shipped"] = _parse_date(row["ship_date"], file_path, i, "ship_date")
        row["_transit_days"] = (row["_delivered"] - row["_shipped"]).days
        if row["_transit_days"] < 0:
            raise DataValidationError(
                f"{file_path}, row {i}: delivered_date {row['delivered_date']} is "
                f"before ship_date {row['ship_date']} — check the dates on "
                f"shipment {row['shipment_id']}."
            )
        row["lane"] = f"{port_region(row['origin_port'])} → {port_region(row['destination_port'])}"
        rows.append(row)
    return rows
