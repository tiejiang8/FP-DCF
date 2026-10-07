# FP-DCF Methodology

This document defines the intended public methodology for `FP-DCF`.

## Objective

`FP-DCF` is designed to compute intrinsic value from public-company statements using a disciplined `FCFF -> WACC -> DCF` pipeline that is robust to imperfect retail-market data providers.

## FCFF Policy

### Operating Tax

- Preferred source: reported statement-level effective tax rate.
- Fallback source: explicit market default or user-provided override.
- Requirement: the output must state which source was used.

### Delta NWC Hierarchy

Use the first reliable source in this order:

1. `delta_nwc`
2. `OpNWC_delta`
3. `NWC_delta`
4. derived operating NWC from current assets/current liabilities, excluding non-operating cash and short-term debt when possible
5. cash-flow fallback such as `ChangeInWorkingCapital`

This is intentionally more conservative than hard-coding a single balance-sheet formula.

### FCFF Construction

Preferred paths:

- `EBIAT + D&A - CapEx - DeltaNWC`
- `CFO + after-tax interest - CapEx`

Selection policy:

- if both paths are available, prefer the `CFO` path
- expose the selected path in structured output
- expose `reconciliation_gap` and `reconciliation_gap_pct` when both paths are available

Anchor-mode policy:

- default `fcff_anchor_mode` is `latest`
- `manual` requires an explicit `fcff_anchor`
- `three_period_average` uses the latest available three periods from the selected path
- `reconciled_average` uses the latest overlapping periods from both paths and averages the two path anchors

Interest policy:

- prefer reported cash-flow `interest_paid` when constructing the `CFO` path
- if `interest_paid` is unavailable but `interest_expense` is available, the engine may proxy it
- proxying `interest_expense` for `interest_paid` must emit a warning

## WACC Policy

The intended `WACC` contract contains:

- risk-free rate
- equity risk premium
- beta
- cost of equity
- pre-tax cost of debt
- marginal tax rate
- equity weight
- debt weight

Capital-structure policy:

- market-value equity should be paired with `total_debt` for debt weight when available
- if `total_debt` is unavailable, `net_debt` may be used only as a fallback proxy
- the chosen proxy must be recorded in `capital_structure_source`
- fallback to `net_debt` must emit a warning

The debt tax shield should use the marginal tax assumption, not the operating tax estimate used in `FCFF`.

An explicit zero tax rate is valid: it removes the tax deduction from operating profit and the debt tax shield. Defaults apply only to missing rates. Missing net debt is assumed to be zero with a warning and degradation flag.

## Valuation Models

### Steady-State Single-Stage DCF

Recommended when the business is mature or the user wants a normalized base-case valuation.

Policy:

- estimate a steady-state `FCFF` anchor
- grow one period forward
- compute terminal enterprise value from `FCFF_1 / (WACC - g)`
- avoid treating historical realized `FCFF` as a forward explicit forecast series

### Two-Stage DCF

Recommended when a higher-growth period is material and defendable.

Policy:

- explicit high-growth stage
- stable terminal stage
- `g_stable < WACC`

### Three-Stage DCF

- stage 1 compounds FCFF at `stage1_growth_rate` for `stage1_years`
- stage 2 linearly fades growth to `stage2_end_growth_rate` over `stage2_years`
- the terminal FCFF grows one additional period at the effective terminal growth rate
- discount both explicit stages and the terminal value at the same WACC
- explicit stage lengths must be positive integers

### Sensitivity and Market-Implied Growth

Sensitivity cells use the same valuation formulas and two-stage alias precedence as the main engine, including the complete three-stage forecast. The default grid retains the exact base WACC and effective (possibly clamped) terminal growth; cells with growth greater than or equal to WACC are invalid. Total enterprise/equity values are not compared with a per-share market price.

For two-stage inputs, legacy `high_growth_rate`/`high_growth_years` take precedence over `stage1_growth_rate`/`stage1_years` when supplied. Zero growth is valid; a zero stage length is not.

Single-stage implied growth supports closed-form (the `auto` default) and explicit bisection. Both respect configured bounds; bisection restricts the Gordon objective to growth below WACC without clamping candidate growth. Multi-stage implied growth solves stage-1 growth using bisection. `tolerance` is an absolute convergence threshold for the target residual or growth interval width; consult the reported residual when assessing economic precision. Bounds must be finite and satisfy `-1 < lower_bound < upper_bound`; iteration limits must be positive integers.

An explicitly supplied market enterprise value takes precedence over price-derived EV for every model. Inconsistent EV and price inputs emit a warning. Missing shares or net debt do not block an EV-only target.

### Provider Data and Cache

TTM flow aggregates require four consecutive quarters. CN cumulative statement values are converted to quarterly flows only when the previous cumulative period is available; missing periods are not treated as zero. Reported tax-rate ratios are never summed as quarterly cash flows.

Cache freshness measures time since fetch, not the age of the underlying financial report. Price-sensitive snapshots default to a 24-hour threshold; statement-only snapshots default to 168 hours. Positive finite `normalization.max_cache_age_hours` overrides the threshold. Stale data remains cached and produces warnings/degradation; `--refresh-provider` explicitly fetches again. Missing or future cache timestamps have unknown freshness. Cache format v4 invalidates earlier normalization results and uses unique temporary files for concurrent writes.

The engine does not yet construct a separate NOPAT/ROIC/reinvestment forecast. Such a forecast must be prepared externally and supplied as a manual FCFF anchor.

## Reliability Flags

The engine should emit diagnostics when:

- tax inputs are defaulted
- shares outstanding are stale or missing
- debt cost is defaulted
- working-capital inputs are missing or degraded
- the result is dominated by terminal value
- the company appears financial-like under an industrial DCF workflow

## Public Contract Direction

The public interface should be machine-readable first and include:

- assumptions
- source labels
- diagnostics
- degradation flags
- valuation outputs

Human-readable reports can be layered on top, but they should not replace the structured contract.
