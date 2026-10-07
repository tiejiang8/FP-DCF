"""Runtime validation shared by manual and provider-backed entry points."""

from math import isfinite


def finite_number(value, *, name: str) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if isinstance(value, bool) or not isfinite(numeric):
        raise ValueError(f"{name} must be a finite number")
    return numeric


def validate_payload(payload: dict) -> None:
    if not isinstance(payload, dict):
        raise TypeError("payload must be a dict")
    for key in (
        "assumptions",
        "fundamentals",
        "market_inputs",
        "market_implied_growth",
        "normalization",
        "sensitivity",
    ):
        value = payload.get(key)
        if value is not None and not isinstance(value, dict):
            raise TypeError(f"payload.{key} must be an object when provided")

    numeric_fields = {
        "assumptions": (
            "effective_tax_rate",
            "marginal_tax_rate",
            "risk_free_rate",
            "equity_risk_premium",
            "beta",
            "pre_tax_cost_of_debt",
            "equity_weight",
            "debt_weight",
            "terminal_growth_rate",
            "high_growth_rate",
            "stage1_growth_rate",
            "stage2_end_growth_rate",
        ),
        "fundamentals": (
            "fcff_anchor",
            "ebit",
            "ocf",
            "da",
            "capex",
            "delta_nwc",
            "op_nwc_delta",
            "nwc_delta",
            "change_in_working_capital",
            "interest_paid",
            "interest_expense",
            "net_debt",
            "shares_out",
            "market_price",
        ),
        "market_inputs": (
            "enterprise_value_market",
            "market_price",
            "shares_out",
            "net_debt",
        ),
    }
    for key, fields in numeric_fields.items():
        block = payload.get(key) or {}
        for field in fields:
            value = block.get(field)
            if value not in (None, ""):
                finite_number(value, name=f"{key}.{field}")
