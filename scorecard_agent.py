#!/usr/bin/env python3
"""Carrier Scorecard Intelligence Agent.

Analyzes carrier performance across lanes, ranks reliability, flags
outliers, and quantifies the dollar impact of switching underperforming
carriers to better ones.

Two run modes:
  --offline   Runs the deterministic pipeline directly (no API key needed).
  (default)   Wraps the pipeline in a Claude tool-use agent loop that
              reasons about the scorecard and writes an intelligence
              narrative. Requires ANTHROPIC_API_KEY.

Usage:
    python scorecard_agent.py --shipments data/shipments.csv --offline
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from tools.data_loader import DataValidationError, load_shipments
from tools.metrics import calculate_metrics, compare_carriers_on_lane, detect_outliers, group_by_carrier_lane
from tools.reporting import generate_intelligence_report, print_report
from tools.switching import estimate_switching_benefit, project_annual_savings

MODEL = "claude-sonnet-4-6"


def run_pipeline(shipments_path: str) -> dict[str, Any]:
    """Deterministic core: load, aggregate, rank, flag outliers, quantify savings."""
    shipments = load_shipments(shipments_path)
    if not shipments:
        raise ValueError("No shipment records found.")

    grouped = group_by_carrier_lane(shipments)

    metrics_by_carrier_lane: dict[str, dict[str, dict]] = {
        carrier: {lane: calculate_metrics(recs) for lane, recs in lanes.items()}
        for carrier, lanes in grouped.items()
    }

    lanes = sorted({s["lane"] for s in shipments})
    scorecard = {lane: compare_carriers_on_lane(lane, metrics_by_carrier_lane) for lane in lanes}

    outliers = detect_outliers(scorecard)

    switching_benefits = []
    for lane, ranked in scorecard.items():
        if len(ranked) < 2:
            continue
        best = ranked[0]
        for worst in ranked[1:]:
            if worst["score"] < best["score"]:
                switching_benefits.append(estimate_switching_benefit(worst, best, lane))

    annual_savings = project_annual_savings(switching_benefits)

    dates = sorted(s["ship_date"] for s in shipments)
    date_range = f"{dates[0]} to {dates[-1]}"

    return generate_intelligence_report(
        shipments_analyzed=len(shipments),
        date_range=date_range,
        scorecard=scorecard,
        outliers=outliers,
        switching_benefits=switching_benefits,
        projected_annual_savings=annual_savings,
    )


# ---------------------------------------------------------------------------
# Claude agent orchestration layer
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "name": "run_pipeline",
        "description": (
            "Run the carrier scorecard pipeline: load shipment history, "
            "compute on-time / transit / cost metrics per carrier-lane, "
            "rank carriers, flag outliers, and quantify switching savings."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"shipments_path": {"type": "string"}},
            "required": ["shipments_path"],
        },
    }
]

SYSTEM_PROMPT = """\
You are a procurement intelligence agent analyzing carrier performance
data. You have one tool available: run_pipeline, which returns a
structured scorecard, outlier list, and switching-savings estimate.

Call the tool with the given file path. Then write a short intelligence
brief (6-9 sentences) for a procurement lead: state how many carriers
and lanes were analyzed, name the worst outlier and why it matters,
state the single best savings opportunity in dollar terms, and close
with a clear recommendation. Speak in business terms (dollars, days,
percent), not statistics jargon.
"""


def run_agent(shipments_path: str) -> None:
    try:
        import anthropic
    except ImportError:
        print("The 'anthropic' package is required for live mode. Install it with:")
        print("    pip install anthropic")
        print("Or run with --offline to skip the API entirely.")
        sys.exit(1)

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set. Either export it, or run with --offline.")
        sys.exit(1)

    client = anthropic.Anthropic()
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": (
                f"Run the carrier scorecard pipeline on shipments_path={shipments_path}, "
                "then write the procurement intelligence brief."
            ),
        }
    ]

    report: dict[str, Any] | None = None

    for _ in range(4):
        response = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
        )
        messages.append({"role": "assistant", "content": response.content})

        tool_calls = [b for b in response.content if b.type == "tool_use"]
        if not tool_calls:
            final_text = "".join(b.text for b in response.content if b.type == "text")
            print(final_text)
            break

        tool_results = []
        for call in tool_calls:
            if call.name == "run_pipeline":
                report = run_pipeline(**call.input)
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                        "content": json.dumps(report),
                    }
                )
        messages.append({"role": "user", "content": tool_results})

    if report is not None:
        print("\n" + "=" * 50)
        print_report(report)


def main() -> None:
    parser = argparse.ArgumentParser(description="Carrier Scorecard Intelligence Agent")
    parser.add_argument("--shipments", default="data/shipments.csv")
    parser.add_argument("--output", default=None, help="Optional path to write the JSON report")
    parser.add_argument("--offline", action="store_true", help="Run deterministic pipeline only, no API call")
    args = parser.parse_args()

    try:
        report = run_pipeline(args.shipments)
        if args.offline:
            print_report(report)
        else:
            run_agent(args.shipments)
    except DataValidationError as e:
        # Data problems are the user's to fix, not a bug — print the
        # located message without a traceback and exit non-zero.
        print(f"Input data error: {e}", file=sys.stderr)
        sys.exit(2)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, default=str)
        print(f"\nFull report written to {args.output}")


if __name__ == "__main__":
    main()
