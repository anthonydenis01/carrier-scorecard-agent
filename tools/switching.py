"""Carrier-switch benefit estimation for procurement decisions."""
from __future__ import annotations

from typing import Any

# Assumed monthly volume per lane-carrier pair when the data doesn't let us
# infer real cadence. In a production version this would come from the
# shipment history's actual date range instead of a flat assumption.
DEFAULT_MONTHLY_VOLUME = 20


def estimate_switching_benefit(
    from_entry: dict[str, Any],
    to_entry: dict[str, Any],
    lane: str,
    monthly_volume: int = DEFAULT_MONTHLY_VOLUME,
) -> dict[str, Any]:
    """Estimate time/cost saved switching volume from one carrier to a better one on a lane."""
    time_saved = round(from_entry["avg_transit_days"] - to_entry["avg_transit_days"], 1)
    cost_saved_per_container = round(from_entry["cost_per_teu"] - to_entry["cost_per_teu"], 2)
    total_monthly_savings = round(cost_saved_per_container * monthly_volume, 2)

    return {
        "from": from_entry["carrier"],
        "to": to_entry["carrier"],
        "lane": lane,
        "monthly_volume": monthly_volume,
        "time_saved_per_container": time_saved,
        "cost_saved_per_container": cost_saved_per_container,
        "total_monthly_savings": total_monthly_savings,
    }


def project_annual_savings(switching_benefits: list[dict[str, Any]]) -> float:
    monthly_total = sum(b["total_monthly_savings"] for b in switching_benefits if b["total_monthly_savings"] > 0)
    return round(monthly_total * 12, 2)
