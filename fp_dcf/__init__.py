"""FP-DCF public package scaffold."""

from .engine import run_valuation
from .market_implied_growth import resolve_market_inputs
from .normalize import normalize_payload
from .schemas import (
    VALUATION_OUTPUT_CONTRACT_VERSION,
    CapitalStructure,
    DataFreshnessSummary,
    FCFFSummary,
    MarketImpliedGrowthInput,
    MarketImpliedGrowthOutput,
    MarketInputsSummary,
    SensitivityHeatmapOutput,
    TaxAssumptions,
    ValuationOutput,
    ValuationSummary,
    WACCInputs,
)
from .sensitivity import build_wacc_terminal_growth_sensitivity

__all__ = [
    "VALUATION_OUTPUT_CONTRACT_VERSION",
    "CapitalStructure",
    "DataFreshnessSummary",
    "FCFFSummary",
    "MarketImpliedGrowthInput",
    "MarketImpliedGrowthOutput",
    "MarketInputsSummary",
    "SensitivityHeatmapOutput",
    "TaxAssumptions",
    "ValuationOutput",
    "ValuationSummary",
    "WACCInputs",
    "build_wacc_terminal_growth_sensitivity",
    "normalize_payload",
    "resolve_market_inputs",
    "run_valuation",
]

__version__ = "0.6.0"
