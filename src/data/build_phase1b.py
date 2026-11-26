"""CLI builder for Phase 1b: Parquet dataset pipeline + nominal hydraulic baseline."""

from __future__ import annotations

import json
import sys

from src.config import get_settings
from src.data.hydraulic_baseline import build_nominal_hydraulic_baseline
from src.data.parquet_pipeline import build_all_parquet_datasets


def main() -> int:
    settings = get_settings()

    print("=== 1. BUILDING CLEAN PARQUET DATASETS ===")
    pq_report = build_all_parquet_datasets(settings)
    for item in pq_report["timeseries_files"]:
        print(
            f"  {item['output_parquet']:<30s} shape=({item['rows']}, {item['cols']:>2d}) "
            f"sep={item['delimiter']!r} dec={item['decimal']!r} "
            f"NaNs={item['nan_count']} size={item['size_mb']:6.3f} MB "
            f"[{item['start']} -> {item['end']}]"
        )
    print(
        f"  {pq_report['leak_events_parquet']:<30s} total={pq_report['leak_events_total']} "
        f"active_2018={pq_report['leak_events_active_2018']} "
        f"active_2019={pq_report['leak_events_active_2019']}"
    )

    print("\n=== 2. BUILDING NOMINAL HYDRAULIC BASELINE (WNTR) ===")
    base_report = build_nominal_hydraulic_baseline(settings)
    print(json.dumps(base_report, indent=2))

    return 0


if __name__ == "__main__":
    sys.exit(main())
