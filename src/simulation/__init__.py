"""Multi-burst 2019 catalog and in-memory nominal WNTR What-If leak simulator."""

from src.simulation.whatif import (
    WhatIfSimulationResult,
    load_2019_burst_catalog,
    resolve_burst_scenario,
    simulate_whatif_leak,
)

__all__ = [
    "WhatIfSimulationResult",
    "load_2019_burst_catalog",
    "resolve_burst_scenario",
    "simulate_whatif_leak",
]
