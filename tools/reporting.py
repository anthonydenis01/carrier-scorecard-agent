"""Intelligence report generation for the Carrier Scorecard Agent."""
from __future__ import annotations

from datetime import date
from typing import Any


def generate_intelligence_report(
    shipments_analyzed: int,
    date_range: str,
    scorecard: dict[str, list[dict[str, Any]]],
    outliers: list[dict[str, Any]],
    switching_benefits: list[dict[str, Any]],
    projected_annual_savings: float,
) -> dict[str, Any]:
    top_rec = "No high-confidence recommendation — insufficient volume differential detected."
    best_benefit = max(switching_benefits, key=lambda b: b["total_monthly_savings"], default=None)
    if best_benefit and best_benefit["total_monthly_savings"] > 0:
        top_rec = (
            f"Switch {best_benefit['monthly_volume']} {best_benefit['lane']} shipments/month "
            f"from {best_benefit['from']} to {best_benefit['to']}. "
            f"Saves {best_benefit['time_saved_per_container']} days, "
            f"${best_benefit['total_monthly_savings']:,.0f}/month."
        )

    carriers = {c for ranked in scorecard.values() for c in [r["carrier"] for r in ranked]}

    return {
        "date_analyzed": str(date.today()),
        "shipments_analyzed": shipments_analyzed,
        "date_range": date_range,
        "scorecard": scorecard,
        "outliers": outliers,
        "switching_benefits": switching_benefits,
        "projected_annual_savings": projected_annual_savings,
        "top_recommendation": top_rec,
        "summary": (
            f"Analyzed {shipments_analyzed} shipments across {len(carriers)} carriers, "
            f"{len(scorecard)} lanes. Identified {len(outliers)} outlier carrier(s). "
            f"Projected savings: ${projected_annual_savings:,.0f}/year via optimization."
        ),
    }


def print_report(report: dict[str, Any]) -> None:
    print("===== CARRIER SCORECARD REPORT =====")
    print(f"Date: {report['date_analyzed']}")
    carriers = {c for ranked in report["scorecard"].values() for c in [r["carrier"] for r in ranked]}
    print(
        f"Analyzed: {report['shipments_analyzed']} shipments, {len(carriers)} carriers, "
        f"{len(report['scorecard'])} lanes, {report['date_range']}\n"
    )

    print("TOP PERFORMERS:")
    for lane, ranked in report["scorecard"].items():
        if ranked:
            top = ranked[0]
            print(f"{lane}: {top['carrier']} ({top['on_time_pct']}% on-time, {top['avg_transit_days']} days)")
    print()

    if report["outliers"]:
        print("OUTLIERS:")
        for o in report["outliers"]:
            print(f"{o['carrier']} {o['lane']}: {o['issue']}")
        print()

    print("OPPORTUNITY:")
    print(report["top_recommendation"])
    print()
    print(f"RECOMMENDATION: {report['summary']}")
