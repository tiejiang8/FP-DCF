"""Regression checks for valuation and provider boundary conditions."""

from copy import deepcopy
from math import isfinite
from typing import ClassVar

import pytest

from fp_dcf import (
    build_wacc_terminal_growth_sensitivity,
    normalize_payload,
    run_valuation,
)
from fp_dcf.market_implied_growth import resolve_market_implied_growth_input
from fp_dcf.plotting import _format_metric


def payload_for(model="steady_state_single_stage"):
    return {
        "ticker": "TEST",
        "market": "US",
        "valuation_model": model,
        "assumptions": {
            "effective_tax_rate": 0.0,
            "marginal_tax_rate": 0.0,
            "risk_free_rate": 0.04,
            "equity_risk_premium": 0.05,
            "beta": 1.123456789,
            "pre_tax_cost_of_debt": 0.03,
            "equity_weight": 0.8,
            "debt_weight": 0.2,
            "terminal_growth_rate": 0.03,
            "stage1_growth_rate": 0.12,
            "stage1_years": 3,
            "stage2_end_growth_rate": 0.06,
            "stage2_years": 2,
        },
        "fundamentals": {"fcff_anchor": 100.0, "net_debt": 20.0, "shares_out": 10.0},
    }


@pytest.mark.parametrize("mode", ["latest", "three_period_average"])
def test_zero_tax_preserved_in_both_fcff_paths_and_wacc(mode):
    payload = payload_for()
    payload["assumptions"]["fcff_anchor_mode"] = mode
    fields = {
        "ebit": 100.0,
        "ocf": 90.0,
        "interest_paid": 10.0,
        "da": 10.0,
        "capex": 5.0,
        "delta_nwc": 0.0,
    }
    payload["fundamentals"].pop("fcff_anchor")
    payload["fundamentals"].update(fields)
    payload["fundamentals"]["historical_series"] = {
        key: {"2024-12-31": value, "2025-12-31": value} for key, value in fields.items()
    }
    out = run_valuation(payload)
    assert out.fcff.anchor_ebiat_path == pytest.approx(105.0)
    assert out.fcff.anchor_cfo_path == pytest.approx(95.0)
    assert out.fcff.after_tax_interest == pytest.approx(10.0)
    assert out.wacc_inputs.wacc == pytest.approx(
        0.8 * (0.04 + 1.123456789 * 0.05) + 0.2 * 0.03
    )


@pytest.mark.parametrize(
    "model", ["steady_state_single_stage", "two_stage", "three_stage"]
)
def test_sensitivity_center_matches_precise_base_and_independent_cash_flows(model):
    payload = payload_for(model)
    out = run_valuation(payload)
    heatmap = build_wacc_terminal_growth_sensitivity(
        payload, wacc_range_bps=250, wacc_step_bps=100
    )
    wacc = out.wacc_inputs.wacc
    growth = out.valuation.terminal_growth_rate_effective
    assert heatmap.base_wacc == wacc
    row = heatmap.wacc_values.index(wacc)
    col = heatmap.terminal_growth_values.index(growth)
    schedule = [] if model == "steady_state_single_stage" else [0.12] * 3
    if model == "three_stage":
        schedule += [0.09, 0.06]
    fcff, pv = 100.0, 0.0
    for year, rate in enumerate(schedule, 1):
        fcff *= 1 + rate
        pv += fcff / (1 + wacc) ** year
    pv += fcff * (1 + growth) / (wacc - growth) / (1 + wacc) ** len(schedule)
    assert heatmap.matrix[row][col] == pytest.approx((pv - 20) / 10, rel=1e-12)
    assert heatmap.matrix[row][col] == pytest.approx(
        heatmap.base_metric_value, rel=1e-12
    )


@pytest.mark.parametrize("legacy_rate,alias_rate", [(0.0, 0.2), (0.15, 0.0)])
def test_sensitivity_respects_legacy_two_stage_precedence(legacy_rate, alias_rate):
    payload = payload_for("two_stage")
    payload["assumptions"].update(
        high_growth_rate=legacy_rate,
        stage1_growth_rate=alias_rate,
        high_growth_years=2,
        stage1_years=8,
        beta=1.0,
    )
    heatmap = build_wacc_terminal_growth_sensitivity(payload)
    row = heatmap.wacc_values.index(heatmap.base_wacc)
    col = heatmap.terminal_growth_values.index(heatmap.base_terminal_growth_rate)
    assert heatmap.matrix[row][col] == pytest.approx(
        heatmap.base_metric_value, rel=1e-12
    )


@pytest.mark.parametrize(
    "model", ["steady_state_single_stage", "two_stage", "three_stage"]
)
def test_sensitivity_uses_effective_clamped_terminal_growth(model):
    payload = payload_for(model)
    payload["assumptions"].update(
        risk_free_rate=0.002,
        equity_risk_premium=0.0,
        pre_tax_cost_of_debt=0.002,
        terminal_growth_rate=0.03,
    )
    heatmap = build_wacc_terminal_growth_sensitivity(payload)
    assert heatmap.base_terminal_growth_rate == 0.0
    row = heatmap.wacc_values.index(heatmap.base_wacc)
    col = heatmap.terminal_growth_values.index(0.0)
    assert heatmap.matrix[row][col] == pytest.approx(
        heatmap.base_metric_value, rel=1e-12
    )


@pytest.mark.parametrize("years", [0, -1, 2.5, True, "nan"])
def test_two_stage_rejects_invalid_explicit_years(years):
    payload = payload_for("two_stage")
    payload["assumptions"]["stage1_years"] = years
    with pytest.raises(ValueError, match="stage1_years"):
        run_valuation(payload)


@pytest.mark.parametrize("solver", ["closed_form", "bisection"])
def test_single_stage_solver_round_trip_and_bounds(solver):
    payload = payload_for()
    target = run_valuation(payload).valuation.enterprise_value
    payload["market_inputs"] = {"enterprise_value_market": target}
    payload["market_implied_growth"] = {
        "enabled": True,
        "solver": solver,
        "lower_bound": 0.02,
        "upper_bound": 0.04,
        "tolerance": 1e-10,
    }
    solved = run_valuation(payload).market_implied_growth
    assert solved.success
    assert solved.solver_used == solver
    assert solved.solved_value == pytest.approx(0.03, abs=1e-9)
    assert isfinite(solved.residual)
    payload["market_implied_growth"].update(lower_bound=0.04, upper_bound=0.05)
    failed = run_valuation(payload).market_implied_growth
    assert not failed.success
    assert failed.solved_value is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_iterations", 1.5),
        ("max_iterations", True),
        ("tolerance", "nan"),
        ("upper_bound", "inf"),
        ("lower_bound", -1.0),
        ("lower_bound", "oops"),
    ],
)
def test_solver_rejects_invalid_explicit_configuration(field, value):
    with pytest.raises(ValueError, match=field):
        resolve_market_implied_growth_input(
            {"market_implied_growth": {"enabled": True, field: value}}
        )


@pytest.mark.parametrize(
    "model", ["steady_state_single_stage", "two_stage", "three_stage"]
)
def test_explicit_market_ev_takes_precedence_over_price(model):
    payload = payload_for(model)
    target = run_valuation(payload).valuation.enterprise_value
    payload["market_inputs"] = {"enterprise_value_market": target, "market_price": 1.0}
    payload["market_implied_growth"] = {"enabled": True}
    solved = run_valuation(payload).market_implied_growth
    assert solved.success
    assert solved.solved_value == pytest.approx(
        0.03 if model == "steady_state_single_stage" else 0.12, abs=1e-6
    )


def test_manual_cfo_inputs_do_not_trigger_provider(monkeypatch):
    import fp_dcf.normalize as normalization

    def unexpected_provider(*args, **kwargs):
        pytest.fail("Complete manual CFO input must not trigger a network provider")

    monkeypatch.setattr(normalization, "_provider_handlers", unexpected_provider)
    payload = payload_for()
    payload["fundamentals"].pop("fcff_anchor")
    payload["fundamentals"].update(ocf=100.0, interest_paid=0.0, capex=10.0)
    normalized = normalize_payload(payload)
    assert normalized == payload
    assert run_valuation(normalized).fcff.anchor == pytest.approx(90.0)


@pytest.mark.parametrize("function", [run_valuation, normalize_payload])
@pytest.mark.parametrize(
    "field", ["assumptions", "fundamentals", "market_inputs", "normalization"]
)
def test_invalid_nested_objects_fail_clearly(function, field):
    payload = deepcopy(payload_for())
    payload[field] = []
    with pytest.raises(TypeError, match=field):
        function(payload)


@pytest.mark.parametrize("metric", ["enterprise_value", "equity_value"])
def test_total_values_do_not_show_upside_against_per_share_price(metric):
    assert "\n" not in _format_metric(1000000.0, metric, "USD", market_price=100.0)


@pytest.mark.parametrize(
    "axis,values",
    [
        ("wacc_values", []),
        ("wacc_values", [float("nan")]),
        ("terminal_growth_values", [float("inf")]),
        ("wacc_values", [0.0]),
    ],
)
def test_sensitivity_rejects_empty_or_nonfinite_axes(axis, values):
    with pytest.raises(ValueError, match=axis):
        build_wacc_terminal_growth_sensitivity(payload_for(), **{axis: values})


@pytest.mark.parametrize("provider", ["yahoo", "akshare_baostock"])
def test_ttm_does_not_bridge_missing_quarters(provider):
    import importlib

    import pandas as pd

    module = importlib.import_module(f"fp_dcf.providers.{provider}")
    dates = pd.to_datetime(["2024-03-31", "2024-06-30", "2024-12-31", "2025-03-31"])
    assert module._annualize_flow(
        pd.Series([10.0, 20.0, 40.0, 10.0], index=dates), "TTM"
    ).empty


def test_cn_missing_prior_cumulative_period_is_not_assumed_zero():
    import pandas as pd

    from fp_dcf.providers.akshare_baostock import _convert_cumulative_to_quarterly

    dates = pd.to_datetime(["2025-06-30", "2025-09-30"])
    quarters = _convert_cumulative_to_quarterly(pd.Series([25.0, 40.0], index=dates))
    assert dates[0] not in quarters.index
    assert quarters.loc[dates[1]] == 15.0


def test_yahoo_ttm_tax_rate_fallback_is_a_ratio():
    import pandas as pd

    from fp_dcf.providers.yahoo import _extract_latest_snapshot

    dates = pd.to_datetime(["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"])

    class FakeTicker:
        quarterly_financials = pd.DataFrame(
            {d: {"Operating Income": 100.0, "Tax Rate For Calcs": 0.2} for d in dates}
        )
        quarterly_balance_sheet = pd.DataFrame({d: {"Net Debt": 20.0} for d in dates})
        quarterly_cashflow = pd.DataFrame(
            {d: {"Operating Cash Flow": 90.0} for d in dates}
        )
        fast_info: ClassVar[dict] = {}

        def get_shares_full(self, **kwargs):
            return pd.Series(dtype=float)

        def history(self, **kwargs):
            return pd.DataFrame()

        def get_info(self):
            return {}

    out = _extract_latest_snapshot(FakeTicker(), "TTM", "US")
    assert out["assumptions"]["effective_tax_rate"] == pytest.approx(0.2)


def test_future_cache_timestamp_is_unknown():
    from datetime import datetime, timedelta, timezone

    from fp_dcf.normalize import _provider_data_freshness

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    freshness = _provider_data_freshness(
        "yahoo", {}, now=now, cache_created_at=(now + timedelta(days=2)).isoformat()
    )
    assert freshness["freshness_class"] == "unknown"
    assert freshness["requires_refresh"]


@pytest.mark.parametrize("value", [float("inf"), float("nan"), 0.0, -1.0])
def test_invalid_explicit_cache_age_is_rejected(value):
    from fp_dcf.normalize import _freshness_max_cache_age_hours

    with pytest.raises(ValueError, match="max_cache_age_hours"):
        _freshness_max_cache_age_hours(
            {"normalization": {"max_cache_age_hours": value}}, {}
        )


def test_provider_cache_writes_are_safe_for_concurrent_requests(tmp_path, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from threading import Barrier

    from fp_dcf.normalize import _write_provider_snapshot

    barrier = Barrier(4)
    original_replace = Path.replace

    def synchronized_replace(self, target):
        barrier.wait(timeout=10)
        return original_replace(self, target)

    monkeypatch.setattr(Path, "replace", synchronized_replace)
    path = tmp_path / "snapshot.json"
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(
            pool.map(lambda i: _write_provider_snapshot(path, {"writer": i}), range(4))
        )
    assert json.loads(path.read_text())["snapshot"]["writer"] in range(4)
    assert list(tmp_path.glob("*.tmp")) == []


def test_cli_preserves_zero_sensitivity_range_and_rejects_fractional_steps():
    from fp_dcf.cli import _resolve_sensitivity_request, build_parser

    payload = payload_for()
    payload["sensitivity"] = {"wacc_range_bps": 0, "growth_range_bps": 0}
    args = build_parser().parse_args([])
    request = _resolve_sensitivity_request(payload, args)
    assert request["wacc_range_bps"] == 0
    assert request["growth_range_bps"] == 0
    payload["sensitivity"]["wacc_step_bps"] = 0.5
    with pytest.raises(ValueError, match="wacc_step_bps"):
        _resolve_sensitivity_request(payload, args)


def test_cli_creates_nested_json_directory_without_charts(tmp_path):
    import json

    from fp_dcf.cli import main

    source = tmp_path / "input.json"
    source.write_text(json.dumps(payload_for()))
    target = tmp_path / "nested" / "out.json"
    assert (
        main(["--input", str(source), "--output", str(target), "--no-sensitivity"]) == 0
    )
    assert json.loads(target.read_text())["valuation"]["enterprise_value"] > 0


def test_cli_rejects_nonstandard_json_numbers_before_provider_access(tmp_path, capsys):
    from fp_dcf.cli import main

    source = tmp_path / "input.json"
    source.write_text('{"ticker": "TEST", "extra": NaN}')
    assert main(["--input", str(source)]) == 2
    assert "non-finite" in capsys.readouterr().err


def test_missing_net_debt_is_explicitly_degraded():
    payload = payload_for()
    payload["fundamentals"].pop("net_debt")
    out = run_valuation(payload)
    assert out.degraded
    assert "net_debt_missing_assumed_zero" in out.warnings
    assert "degraded_due_to_assumed_zero_net_debt" in out.degradation_reasons


def test_library_does_not_return_infinite_valuation():
    payload = payload_for()
    payload["fundamentals"]["fcff_anchor"] = 1e308
    with pytest.raises(ValueError, match="finite"):
        run_valuation(payload)


def test_closed_form_solver_scales_large_finite_inputs():
    from fp_dcf.engine import _solve_market_implied_growth_single_stage

    result = _solve_market_implied_growth_single_stage(
        fcff_anchor=1e308, wacc=0.1, enterprise_value_market=1e308
    )
    assert result["success"]
    assert result["solved_value"] == pytest.approx(-0.45)


def test_old_cache_format_is_not_reused(tmp_path):
    import json

    from fp_dcf.normalize import _load_provider_cache

    path = tmp_path / "old.json"
    path.write_text(json.dumps({"cache_version": 3, "snapshot": {"fundamentals": {}}}))
    assert _load_provider_cache(path) is None


@pytest.mark.parametrize(
    "block,field,value",
    [
        ("assumptions", "stage1_years", 0),
        ("market_implied_growth", "solver", "unsupported"),
        ("market_implied_growth", "max_iterations", 1.5),
        ("market_implied_growth", "lower_bound", -1.0),
        ("normalization", "max_cache_age_hours", 0),
        ("sensitivity", "wacc_step_bps", 0),
    ],
)
def test_input_contract_rejects_invalid_controls(block, field, value):
    import json
    from pathlib import Path

    from jsonschema import Draft202012Validator, ValidationError

    schema = json.loads(
        (
            Path(__file__).resolve().parents[1]
            / "contracts"
            / "valuation_input.schema.json"
        ).read_text()
    )
    payload = payload_for("three_stage")
    payload.setdefault(block, {})[field] = value
    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate(payload)
