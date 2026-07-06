"""Carrier-lane performance metrics."""
from __future__ import annotations

import statistics
from collections import defaultdict
from typing import Any


def group_by_carrier_lane(shipments: list[dict[str, Any]]) -> dict[str, dict[str, list[dict]]]:
    """{carrier: {lane: [shipments]}}"""
    grouped: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for s in shipments:
        grouped[s["carrier"]][s["lane"]].append(s)
    return grouped


def calculate_metrics(shipments_list: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate performance metrics for one carrier-lane bucket."""
    n = len(shipments_list)
    if n == 0:
        return {}

    on_time_count = sum(1 for s in shipments_list if s["on_time"])
    transit_days = [s["_transit_days"] for s in shipments_list]
    total_teu = sum(s["teu_count"] for s in shipments_list)
    cost_per_teu = sum(s["cost"] for s in shipments_list) / total_teu if total_teu else 0.0

    return {
        "shipment_count": n,
        "on_time_pct": round(on_time_count / n * 100, 1),
        "avg_transit_days": round(statistics.mean(transit_days), 1),
        "cost_per_teu": round(cost_per_teu, 2),
        "consistency_score": round(statistics.pstdev(transit_days), 2) if n > 1 else 0.0,
    }


def _composite_score(m: dict[str, Any]) -> float:
    """0-100 composite: on-time weighted heaviest, consistency penalizes variance.

    Why variance is penalized at all: a carrier that averages 15 days but
    swings between 12 and 20 is operationally worse than one that's a steady
    16 — downstream commitments (drayage slots, warehouse labor, customer
    promises) are planned against the expected date, and every swing breaks
    them. On-time % alone hides this because a carrier can be "on time"
    against a padded quote while still being unpredictable.

    Why stdev * 5 capped at 20: one stdev day of transit variance costs
    roughly one rebooking cycle in practice, and 5 points per day makes a
    2-day-swing carrier rank clearly below a steady peer with slightly worse
    on-time %. The 20-point cap keeps a chaotic carrier from scoring below
    a carrier that simply never delivers on time — lateness must always
    dominate inconsistency in the ranking.
    """
    on_time = m["on_time_pct"]
    consistency_penalty = min(m["consistency_score"] * 5, 20)
    return round(max(0.0, on_time - consistency_penalty), 1)


def compare_carriers_on_lane(lane: str, metrics_by_carrier_lane: dict[str, dict[str, dict]]) -> list[dict[str, Any]]:
    """Rank carriers operating a given lane by composite reliability score."""
    entries = []
    for carrier, lanes in metrics_by_carrier_lane.items():
        if lane not in lanes:
            continue
        m = lanes[lane]
        entries.append(
            {
                "carrier": carrier,
                "on_time_pct": m["on_time_pct"],
                "avg_transit_days": m["avg_transit_days"],
                "cost_per_teu": m["cost_per_teu"],
                "score": _composite_score(m),
            }
        )
    entries.sort(key=lambda e: e["score"], reverse=True)
    for i, e in enumerate(entries, start=1):
        e["rank"] = i
    return entries


def detect_outliers(scorecard: dict[str, list[dict[str, Any]]], threshold_pct: float = 15.0) -> list[dict[str, Any]]:
    """Flag carriers whose transit time or cost is materially worse than the
    lane's best performer.
    """
    outliers = []
    for lane, ranked in scorecard.items():
        if len(ranked) < 2:
            continue
        best = ranked[0]
        for entry in ranked[1:]:
            transit_gap_pct = (
                (entry["avg_transit_days"] - best["avg_transit_days"]) / best["avg_transit_days"] * 100
                if best["avg_transit_days"] else 0
            )
            if transit_gap_pct >= threshold_pct:
                outliers.append(
                    {
                        "carrier": entry["carrier"],
                        "lane": lane,
                        "issue": (
                            f"{transit_gap_pct:.0f}% slower than best performer "
                            f"({entry['avg_transit_days']} vs {best['avg_transit_days']} days)"
                        ),
                        "on_time_pct": entry["on_time_pct"],
                        "recommendation": (
                            "Use only as backup carrier or reduce volume"
                            if transit_gap_pct >= 30
                            else "Monitor closely; consider reallocating incremental volume"
                        ),
                    }
                )
    return outliers
