"""Re-render archived example charts without fetching current market data."""

from __future__ import annotations

import json
from copy import deepcopy
from math import isclose
from pathlib import Path

from fp_dcf import build_wacc_terminal_growth_sensitivity
from fp_dcf.plotting import render_wacc_terminal_growth_heatmap


def refresh_example(output_path: Path, input_path: Path) -> None:
    output = json.loads(output_path.read_text(encoding="utf-8"))
    source = json.loads(input_path.read_text(encoding="utf-8"))
    payload = deepcopy(source)
    # Keep the original statement anchor, market inputs and date. Re-fetching a
    # provider would change the archived valuation and its economic assumptions.
    valuation = output["valuation"]
    assumptions = payload.setdefault("assumptions", {})
    for block in ("tax", "wacc_inputs", "capital_structure"):
        assumptions.update(
            {key: value for key, value in output[block].items() if value is not None}
        )
    assumptions["terminal_growth_rate"] = valuation.get(
        "terminal_growth_rate_effective", valuation["terminal_growth_rate"]
    )
    fundamentals = payload.setdefault("fundamentals", {})
    market = output.get("market_inputs") or {}
    net_debt = market.get(
        "net_debt", valuation["enterprise_value"] - valuation["equity_value"]
    )
    shares = market.get("shares_out") or fundamentals.get("shares_out")
    if shares is None and valuation.get("per_share_value"):
        shares = valuation["equity_value"] / valuation["per_share_value"]
    fundamentals.update(
        fcff_anchor=output["fcff"]["anchor"], net_debt=net_debt, shares_out=shares
    )
    payload["as_of_date"] = output["as_of_date"]
    payload["currency"] = output.get("currency")
    payload.pop("market_implied_growth", None)
    heatmap = build_wacc_terminal_growth_sensitivity(
        payload,
        metric=output["sensitivity"]["metric"],
        market_price=output["sensitivity"].get("market_price"),
    )
    assert isclose(heatmap.base_metric_value, valuation[heatmap.metric], rel_tol=1e-9)
    output["sensitivity"] = heatmap.to_summary_dict(
        exclude_diagnostics=set(heatmap.diagnostics)
        - {
            "sensitivity_heatmap:wacc_x_terminal_growth",
            f"sensitivity_metric:{heatmap.metric}",
        },
        exclude_warnings=set(heatmap.warnings),
    )
    for key in ("sensitivity_heatmap_path", "sensitivity_heatmap_svg_path"):
        path = render_wacc_terminal_growth_heatmap(heatmap, output["artifacts"][key])
        if path.suffix == ".svg":
            # Matplotlib emits trailing spaces in SVG paths; keep generated diffs clean.
            path.write_text("\n".join(line.rstrip() for line in path.read_text().splitlines()) + "\n")
    output_path.write_text(
        json.dumps(output, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    # Artifact paths in these archived JSON files are relative to the repo root.
    if Path.cwd().resolve() != root:
        raise SystemExit("Run from the FP-DCF repository root")
    for output, source in (
        (
            "sample_output_market_implied_growth_three_stage.json",
            "sample_input_market_implied_growth_three_stage.json",
        ),
        (
            "300347.sz_market_implied_growth_three_stage.output.json",
            "300347.sz_market_implied_growth_three_stage.json",
        ),
        (
            "NVDA_three_stage_manual_fundamentals_market_implied.output.json",
            "NVDA_three_stage_manual_fundamentals_market_implied.json",
        ),
    ):
        refresh_example(root / "examples" / output, root / "examples" / source)
        print(f"Updated {output} and its PNG/SVG using archived inputs")
