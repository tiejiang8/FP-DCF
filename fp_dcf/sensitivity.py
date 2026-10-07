from __future__ import annotations

from copy import deepcopy
from math import isfinite

from .engine import (
    _resolve_rate_input,
    _resolve_two_stage_inputs,
    _steady_state_valuation,
    _three_stage_valuation,
    _two_stage_valuation,
    run_valuation,
)
from .schemas import SensitivityHeatmapOutput, ValuationSummary

_METRIC_LABELS = {
    "per_share_value": "Per Share Value",
    "equity_value": "Equity Value",
    "enterprise_value": "Enterprise Value",
}


def _coerce_float(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if isfinite(out) else None


def _grid_around(
    center: float, *, range_bps: int, step_bps: int, floor: float, ceiling: float
) -> list[float]:
    for name, value in (("range_bps", range_bps), ("step_bps", step_bps)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{name} must be an integer")
    if step_bps <= 0:
        raise ValueError("step_bps must be positive")
    if range_bps < 0:
        raise ValueError("range_bps must be non-negative")

    values = {center}
    for offset_bps in range(-range_bps, range_bps + 1, step_bps):
        value = center + (offset_bps / 10000.0)
        if floor <= value <= ceiling:
            values.add(value)

    return sorted(values)


def _explicit_axis(values: list[float], *, name: str, minimum: float) -> list[float]:
    if not values:
        raise ValueError(f"{name} must not be empty")
    axis = []
    for value in values:
        try:
            numeric = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"{name} must contain finite numbers greater than {minimum}"
            ) from exc
        if isinstance(value, bool) or not isfinite(numeric) or numeric <= minimum:
            raise ValueError(
                f"{name} must contain finite numbers greater than {minimum}"
            )
        axis.append(numeric)
    return sorted(set(axis))


def _metric_value(summary: ValuationSummary, metric: str) -> float | None:
    if metric not in _METRIC_LABELS:
        raise ValueError(f"Unsupported sensitivity metric: {metric}")
    return _coerce_float(getattr(summary, metric, None))


def build_wacc_terminal_growth_sensitivity(
    payload: dict,
    *,
    metric: str = "per_share_value",
    market_price: float | None = None,
    wacc_values: list[float] | None = None,
    terminal_growth_values: list[float] | None = None,
    wacc_range_bps: int = 200,
    wacc_step_bps: int = 100,
    growth_range_bps: int = 100,
    growth_step_bps: int = 50,
) -> SensitivityHeatmapOutput:
    if not isinstance(payload, dict):
        raise TypeError("payload must be a dict")
    if metric not in _METRIC_LABELS:
        raise ValueError(f"Unsupported sensitivity metric: {metric}")

    base_payload = deepcopy(payload)
    base_output = run_valuation(base_payload)
    base_metric_value = _metric_value(base_output.valuation, metric)
    if base_metric_value is None:
        raise ValueError(
            f"Unable to compute sensitivity metric '{metric}' from the base valuation. "
            "Choose a different metric or provide the missing fundamentals."
        )

    base_wacc = _coerce_float(base_output.wacc_inputs.wacc)
    base_growth = _coerce_float(base_output.valuation.terminal_growth_rate_effective)
    if base_wacc is None or base_wacc <= 0:
        raise ValueError("Base valuation did not produce a positive WACC")
    if base_growth is None:
        raise ValueError("Base valuation did not produce a terminal growth rate")

    fundamentals = base_payload.get("fundamentals") or {}
    assumptions = base_payload.get("assumptions") or {}
    net_debt = _coerce_float(fundamentals.get("net_debt")) or 0.0
    shares_out = _coerce_float(fundamentals.get("shares_out"))
    fcff_anchor = _coerce_float(base_output.fcff.anchor)
    if fcff_anchor is None:
        raise ValueError("Base valuation did not produce an FCFF anchor")

    valuation_model = str(base_output.valuation_model or "steady_state_single_stage")
    stage_inputs = {}
    if valuation_model == "two_stage":
        rate, years = _resolve_two_stage_inputs(assumptions, [])
        stage_inputs = {"growth_rate_high": rate, "years_high": years}
    elif valuation_model == "three_stage":
        stage_inputs = {
            name: _resolve_rate_input(
                assumptions, name, low=0.0, high=1.0, warnings=[], required=True
            )
            for name in ("stage1_growth_rate", "stage2_end_growth_rate")
        }
        stage_inputs.update(
            stage1_years=base_output.valuation.stage1_years,
            stage2_years=base_output.valuation.stage2_years,
            stage2_decay_mode=base_output.valuation.stage2_decay_mode,
        )

    wacc_axis = (
        _explicit_axis(wacc_values, name="wacc_values", minimum=0.0)
        if wacc_values is not None
        else _grid_around(
            base_wacc,
            range_bps=wacc_range_bps,
            step_bps=wacc_step_bps,
            floor=1e-12,
            ceiling=0.5,
        )
    )
    growth_axis = (
        _explicit_axis(
            terminal_growth_values, name="terminal_growth_values", minimum=-1.0
        )
        if terminal_growth_values is not None
        else _grid_around(
            base_growth,
            range_bps=growth_range_bps,
            step_bps=growth_step_bps,
            floor=0.0,
            ceiling=0.15,
        )
    )

    invalid_cells = 0
    matrix: list[list[float | None]] = []
    for wacc in wacc_axis:
        row: list[float | None] = []
        for growth in growth_axis:
            if growth >= wacc:
                invalid_cells += 1
                row.append(None)
                continue
            common = {
                "fcff_anchor": fcff_anchor,
                "wacc": wacc,
                "net_debt": net_debt,
                "shares_out": shares_out,
                "warnings": [],
            }
            if valuation_model == "two_stage":
                summary = _two_stage_valuation(
                    **common, **stage_inputs, growth_rate_stable=growth
                )
            elif valuation_model == "three_stage":
                summary = _three_stage_valuation(
                    **common, **stage_inputs, terminal_growth_rate=growth
                )
            else:
                summary = _steady_state_valuation(**common, growth_rate=growth)
            value = _metric_value(summary, metric)
            if value is None and getattr(summary, metric) is not None:
                raise ValueError("Sensitivity valuation produced a non-finite result")
            row.append(value)
        matrix.append(row)

    diagnostics = list(base_output.diagnostics)
    warnings = list(base_output.warnings)
    diagnostics.append("sensitivity_heatmap:wacc_x_terminal_growth")
    diagnostics.append(f"sensitivity_metric:{metric}")
    if invalid_cells:
        diagnostics.append(f"sensitivity_invalid_cells:{invalid_cells}")

    return SensitivityHeatmapOutput(
        ticker=base_output.ticker,
        market=base_output.market,
        currency=base_output.currency,
        as_of_date=base_output.as_of_date,
        valuation_model=valuation_model,
        metric=metric,
        metric_label=_METRIC_LABELS[metric],
        base_wacc=base_wacc,
        base_terminal_growth_rate=base_growth,
        base_metric_value=base_metric_value,
        market_price=market_price,
        wacc_values=wacc_axis,
        terminal_growth_values=growth_axis,
        matrix=matrix,
        diagnostics=diagnostics,
        warnings=warnings,
    )
