"""Test suite for the Carrier Scorecard Agent's deterministic core.

Run with:  python -m pytest tests/ -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from tools.data_loader import DataValidationError, load_shipments, port_region
from tools.metrics import (
    _composite_score,
    calculate_metrics,
    compare_carriers_on_lane,
    detect_outliers,
    group_by_carrier_lane,
)
from tools.switching import estimate_switching_benefit, project_annual_savings
from scorecard_agent import run_pipeline

DATA = PROJECT_ROOT / "data"


def _shipment(carrier="Maersk", lane=("Singapore", "Los Angeles"),
              transit=15, cost=2300.0, teu=1, on_time=True, sid="S1"):
    from datetime import date, timedelta
    shipped = date(2025, 6, 1)
    return {
        "shipment_id": sid, "carrier": carrier,
        "origin_port": lane[0], "destination_port": lane[1],
        "ship_date": str(shipped), "delivered_date": str(shipped + timedelta(days=transit)),
        "expected_delivery_date": str(shipped + timedelta(days=15)),
        "cost": cost, "teu_count": teu, "on_time": on_time,
        "_shipped": shipped, "_delivered": shipped + timedelta(days=transit),
        "_transit_days": transit, "lane": f"{lane[0]}-{lane[1]}",
    }


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

class TestMetrics:
    def test_basic_aggregation(self):
        m = calculate_metrics([
            _shipment(transit=14, on_time=True),
            _shipment(transit=16, on_time=False),
        ])
        assert m["shipment_count"] == 2
        assert m["on_time_pct"] == 50.0
        assert m["avg_transit_days"] == 15.0

    def test_cost_per_teu_uses_teu_count_not_shipment_count(self):
        """A 2-TEU shipment at $4600 is $2300/TEU, not $4600/shipment —
        procurement compares per-TEU, so the denominator matters."""
        m = calculate_metrics([_shipment(cost=4600.0, teu=2)])
        assert m["cost_per_teu"] == 2300.0

    def test_empty_bucket_returns_empty(self):
        assert calculate_metrics([]) == {}

    def test_grouping(self):
        grouped = group_by_carrier_lane([
            _shipment(carrier="Maersk"), _shipment(carrier="Cosco"),
            _shipment(carrier="Maersk", lane=("Shanghai", "New York")),
        ])
        assert set(grouped.keys()) == {"Maersk", "Cosco"}
        assert len(grouped["Maersk"]) == 2  # two lanes


# ---------------------------------------------------------------------------
# Composite score
# ---------------------------------------------------------------------------

class TestCompositeScore:
    def test_perfect_carrier(self):
        assert _composite_score({"on_time_pct": 100.0, "consistency_score": 0.0}) == 100.0

    def test_variance_penalized(self):
        """Steady 90% on-time beats erratic 95% — variance breaks
        downstream planning even when averages look fine."""
        steady = _composite_score({"on_time_pct": 90.0, "consistency_score": 0.5})
        erratic = _composite_score({"on_time_pct": 95.0, "consistency_score": 3.0})
        assert steady > erratic

    def test_penalty_capped_at_20(self):
        """Chaos alone can't sink a carrier below one that never delivers:
        lateness must dominate inconsistency."""
        chaotic = _composite_score({"on_time_pct": 80.0, "consistency_score": 100.0})
        assert chaotic == 60.0  # 80 - capped 20, not 80 - 500

    def test_floor_at_zero(self):
        assert _composite_score({"on_time_pct": 10.0, "consistency_score": 10.0}) == 0.0


# ---------------------------------------------------------------------------
# Ranking and outliers
# ---------------------------------------------------------------------------

class TestRankingOutliers:
    def _metrics(self):
        fast = [_shipment(carrier="Fast", transit=14, sid=f"F{i}") for i in range(5)]
        slow = [_shipment(carrier="Slow", transit=18, sid=f"S{i}") for i in range(5)]
        return {
            "Fast": {"Singapore-Los Angeles": calculate_metrics(fast)},
            "Slow": {"Singapore-Los Angeles": calculate_metrics(slow)},
        }

    def test_ranking_orders_by_score(self):
        ranked = compare_carriers_on_lane("Singapore-Los Angeles", self._metrics())
        assert ranked[0]["carrier"] == "Fast"
        assert ranked[0]["rank"] == 1
        assert ranked[1]["rank"] == 2

    def test_outlier_detected_above_threshold(self):
        """18 vs 14 days = ~29% slower — well past the 15% threshold."""
        scorecard = {"Singapore-Los Angeles": compare_carriers_on_lane(
            "Singapore-Los Angeles", self._metrics())}
        outliers = detect_outliers(scorecard)
        assert len(outliers) == 1
        assert outliers[0]["carrier"] == "Slow"

    def test_single_carrier_lane_has_no_outliers(self):
        """Can't be an outlier with no peers to compare against."""
        solo = {"Fast": {"Lane-X": calculate_metrics([_shipment(carrier="Fast")])}}
        scorecard = {"Lane-X": compare_carriers_on_lane("Lane-X", solo)}
        assert detect_outliers(scorecard) == []


# ---------------------------------------------------------------------------
# Switching benefits
# ---------------------------------------------------------------------------

class TestSwitching:
    def test_benefit_math(self):
        worse = {"carrier": "Slow", "avg_transit_days": 18.0, "cost_per_teu": 2400.0}
        better = {"carrier": "Fast", "avg_transit_days": 14.0, "cost_per_teu": 2300.0}
        b = estimate_switching_benefit(worse, better, "Lane-X", monthly_volume=10)
        assert b["time_saved_per_container"] == 4.0
        assert b["cost_saved_per_container"] == 100.0
        assert b["total_monthly_savings"] == 1000.0

    def test_annual_projection_ignores_negative_benefits(self):
        """A 'switch' that costs more must not inflate the savings number —
        credibility of the headline figure depends on it."""
        total = project_annual_savings([
            {"total_monthly_savings": 1000.0},
            {"total_monthly_savings": -500.0},
        ])
        assert total == 12000.0


# ---------------------------------------------------------------------------
# Data loader validation
# ---------------------------------------------------------------------------

class TestDataLoaderErrors:
    def test_missing_file(self):
        with pytest.raises(DataValidationError, match="not found"):
            load_shipments("data/does_not_exist.csv")

    def test_empty_file(self, tmp_path):
        p = tmp_path / "empty.csv"
        p.write_text("")
        with pytest.raises(DataValidationError, match="empty"):
            load_shipments(str(p))

    def test_missing_column_named(self, tmp_path):
        p = tmp_path / "bad.csv"
        p.write_text("shipment_id,carrier\nS1,Maersk\n")
        with pytest.raises(DataValidationError, match="cost"):
            load_shipments(str(p))

    HEADER = ("shipment_id,carrier,origin_port,destination_port,ship_date,"
              "delivered_date,expected_delivery_date,cost,teu_count,on_time\n")

    def test_bad_cost_located(self, tmp_path):
        p = tmp_path / "bad_cost.csv"
        p.write_text(self.HEADER +
            "S1,Maersk,Singapore,LA,2025-06-01,2025-06-16,2025-06-16,expensive,1,yes\n")
        with pytest.raises(DataValidationError, match=r"row 1.*cost.*expensive"):
            load_shipments(str(p))

    def test_bad_date_located(self, tmp_path):
        p = tmp_path / "bad_date.csv"
        p.write_text(self.HEADER +
            "S1,Maersk,Singapore,LA,2025-06-01,June 16th,2025-06-16,2300,1,yes\n")
        with pytest.raises(DataValidationError, match=r"row 1.*delivered_date.*June 16th"):
            load_shipments(str(p))

    def test_delivered_before_shipped_rejected(self, tmp_path):
        """A negative transit time silently poisons every average it
        touches — better to reject the row loudly at load time."""
        p = tmp_path / "time_travel.csv"
        p.write_text(self.HEADER +
            "S1,Maersk,Singapore,LA,2025-06-16,2025-06-01,2025-06-16,2300,1,yes\n")
        with pytest.raises(DataValidationError, match="before ship_date"):
            load_shipments(str(p))



# ---------------------------------------------------------------------------
# Trade-lane derivation
# ---------------------------------------------------------------------------

class TestTradeLanes:
    HEADER = ("shipment_id,carrier,origin_port,destination_port,ship_date,"
              "delivered_date,expected_delivery_date,cost,teu_count,on_time\n")

    def test_ports_roll_up_to_trade_lane(self, tmp_path):
        """Singapore and Ningbo sailings to different USWC ports must land
        in the SAME lane — big shippers load one trade-lane program from
        many POLs, and comparing carriers per port-pair fragments the
        sample and mistakes network design for performance."""
        p = tmp_path / "ships.csv"
        p.write_text(self.HEADER +
            "S1,Maersk,Singapore,Los Angeles,2025-06-01,2025-06-16,2025-06-16,2300,1,yes\n"
            "S2,Cosco,Ningbo,Long Beach,2025-06-01,2025-06-17,2025-06-16,2400,1,yes\n")
        rows = load_shipments(str(p))
        assert rows[0]["lane"] == rows[1]["lane"] == "Asia → US West Coast"

    def test_unmapped_port_falls_back_to_port_name(self):
        """Unknown ports group at port granularity instead of crashing —
        a client's exotic POL degrades gracefully until mapped."""
        assert port_region("Djibouti") == "Djibouti"
        assert port_region("Rotterdam") == "Europe"


# ---------------------------------------------------------------------------
# End-to-end against shipped sample data
# ---------------------------------------------------------------------------

class TestEndToEnd:
    def test_known_good_numbers_on_sample_data(self):
        """Guards the figures cited in the README and dashboard."""
        report = run_pipeline(str(DATA / "shipments.csv"))
        assert report["shipments_analyzed"] == 520
        assert len(report["scorecard"]) == 5
        assert len(report["outliers"]) == 16
        assert report["projected_annual_savings"] == pytest.approx(463646.4)

    def test_every_lane_ranked_with_contiguous_ranks(self):
        report = run_pipeline(str(DATA / "shipments.csv"))
        for lane, ranked in report["scorecard"].items():
            assert [e["rank"] for e in ranked] == list(range(1, len(ranked) + 1))

    def test_report_schema_keys_stable(self):
        report = run_pipeline(str(DATA / "shipments.csv"))
        assert set(report.keys()) == {
            "date_analyzed", "shipments_analyzed", "date_range", "scorecard",
            "outliers", "switching_benefits", "projected_annual_savings",
            "top_recommendation", "summary",
        }
