from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from jsonschema import ValidationError
from referencing import Registry
from referencing import Resource

from fp_dcf import run_valuation
from fp_dcf import VALUATION_OUTPUT_CONTRACT_VERSION


REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = REPO_ROOT / "contracts"
EXAMPLES_DIR = REPO_ROOT / "examples"


def _load_schemas() -> tuple[dict[str, dict], Registry]:
    schemas: dict[str, dict] = {}
    registry = Registry()
    for path in sorted(CONTRACTS_DIR.glob("*.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        schemas[path.name] = schema
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
    return schemas, registry


SCHEMAS, SCHEMA_REGISTRY = _load_schemas()


def _validate(schema_name: str, instance: dict) -> None:
    schema = SCHEMAS[schema_name]
    validator = Draft202012Validator(
        schema,
        registry=SCHEMA_REGISTRY,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    validator.validate(instance)


def _load_json(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), f"{path} must decode to an object"
    return payload


def _legacy_output_compat_payload(payload: dict) -> dict:
    compat = deepcopy(payload)
    compat.setdefault("contract_version", VALUATION_OUTPUT_CONTRACT_VERSION)
    compat.setdefault("degradation_reasons", [])
    compat.setdefault(
        "data_freshness",
        {
            "provider": "user_supplied",
            "snapshot_as_of": compat.get("as_of_date"),
            "cache_created_at": None,
            "cache_age_hours": None,
            "freshness_class": "user_supplied",
            "requires_refresh": False
        },
    )
    return compat


def _example_paths(kind: str) -> list[Path]:
    paths = sorted(EXAMPLES_DIR.glob("*.json"))
    if kind == "input":
        return [path for path in paths if "output" not in path.name]
    if kind == "output":
        return [path for path in paths if "output" in path.name]
    raise ValueError(kind)


def _market_implied_payload() -> dict:
    return {
        "ticker": "TEST",
        "market": "US",
        "valuation_model": "two_stage",
        "assumptions": {
            "effective_tax_rate": 0.21,
            "marginal_tax_rate": 0.21,
            "risk_free_rate": 0.03,
            "equity_risk_premium": 0.04,
            "beta": 1.0,
            "pre_tax_cost_of_debt": 0.03,
            "equity_weight": 0.7,
            "debt_weight": 0.3,
            "terminal_growth_rate": 0.03,
            "stage1_growth_rate": 0.10,
            "stage1_years": 4
        },
        "fundamentals": {
            "fcff_anchor": 100.0,
            "shares_out": 10.0,
            "net_debt": 20.0
        },
        "market_inputs": {
            "market_price": 120.0
        },
        "market_implied_growth": {
            "enabled": True
        }
    }


@pytest.mark.parametrize("path", _example_paths("input"), ids=lambda path: path.name)
def test_example_inputs_validate_against_schema(path: Path):
    _validate("valuation_input.schema.json", _load_json(path))


@pytest.mark.parametrize("path", _example_paths("output"), ids=lambda path: path.name)
def test_legacy_example_outputs_remain_compatible(path: Path):
    _validate(
        "valuation_output.schema.json",
        _legacy_output_compat_payload(_load_json(path)),
    )


def test_runtime_output_includes_contract_version():
    payload = {
        "ticker": "TEST",
        "market": "US",
        "valuation_model": "two_stage",
        "assumptions": {
            "effective_tax_rate": 0.21,
            "marginal_tax_rate": 0.21,
            "risk_free_rate": 0.03,
            "equity_risk_premium": 0.04,
            "beta": 1.0,
            "pre_tax_cost_of_debt": 0.03,
            "equity_weight": 0.7,
            "debt_weight": 0.3,
            "terminal_growth_rate": 0.03,
            "stage1_growth_rate": 0.10,
            "stage1_years": 4
        },
        "fundamentals": {
            "fcff_anchor": 100.0,
            "shares_out": 10.0,
            "net_debt": 20.0
        }
    }

    out = run_valuation(payload).to_dict()

    assert out["contract_version"] == VALUATION_OUTPUT_CONTRACT_VERSION


def test_runtime_valuation_output_validates_against_strict_schema():
    payload = {
        "ticker": "TEST",
        "market": "US",
        "valuation_model": "two_stage",
        "assumptions": {
            "effective_tax_rate": 0.21,
            "marginal_tax_rate": 0.21,
            "risk_free_rate": 0.03,
            "equity_risk_premium": 0.04,
            "beta": 1.0,
            "pre_tax_cost_of_debt": 0.03,
            "equity_weight": 0.7,
            "debt_weight": 0.3,
            "terminal_growth_rate": 0.03,
            "stage1_growth_rate": 0.10,
            "stage1_years": 4
        },
        "fundamentals": {
            "fcff_anchor": 100.0,
            "shares_out": 10.0,
            "net_debt": 20.0
        }
    }

    out = run_valuation(payload).to_dict()

    _validate("valuation_output.schema.json", out)


def test_runtime_data_freshness_validates_against_schema():
    out = run_valuation(_market_implied_payload()).to_dict()

    assert "data_freshness" in out
    _validate("data_freshness.schema.json", out["data_freshness"])


def test_missing_contract_version_fails_strict_output_schema():
    out = run_valuation(_market_implied_payload()).to_dict()
    out.pop("contract_version")

    with pytest.raises(ValidationError):
        _validate("valuation_output.schema.json", out)


def test_market_implied_growth_output_validates_against_schema():
    payload = _load_json(EXAMPLES_DIR / "sample_output_market_implied_growth_two_stage.json")

    assert "market_implied_growth" in payload
    _validate("market_implied_growth.schema.json", payload["market_implied_growth"])


def test_sensitivity_summary_validates_against_schema():
    payload = _load_json(EXAMPLES_DIR / "sample_output.json")

    assert "sensitivity" in payload
    _validate("sensitivity_summary.schema.json", payload["sensitivity"])


@pytest.mark.parametrize(
    ("schema_name", "payload"),
    [
        (
            "valuation_input.schema.json",
            {
                "market": "US",
                "valuation_model": "steady_state_single_stage",
                "assumptions": {
                    "terminal_growth_rate": 0.03
                }
            },
        ),
        (
            "valuation_output.schema.json",
            {
                "ticker": "AAPL",
                "market": "US",
                "valuation_model": "steady_state_single_stage"
            },
        ),
        (
            "data_freshness.schema.json",
            {
                "provider": "yahoo",
                "requires_refresh": False
            },
        ),
        (
            "market_implied_growth.schema.json",
            {
                "enabled": True,
                "success": True,
                "valuation_model": "two_stage"
            },
        ),
        (
            "sensitivity_summary.schema.json",
            {
                "metric": "per_share_value",
                "metric_label": "Per Share Value"
            },
        ),
    ],
)
def test_missing_required_fields_fail_schema_validation(schema_name: str, payload: dict):
    with pytest.raises(ValidationError):
        _validate(schema_name, payload)
