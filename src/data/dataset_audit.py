"""Day-1 audit script for the real BattLeDIM 2020 files configured in .env."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from src.config import get_settings
from src.data.csv_utils import read_battledim_csv
from src.data.graph_loader import load_network_graph, run_wntr_sanity_check


def _audit_csv_file(csv_path: Path) -> tuple[pd.DataFrame, dict[str, object]]:
    df, fmt = read_battledim_csv(csv_path)
    first_col = df.columns[0]
    info: dict[str, object] = {
        "file": csv_path.name,
        "delimiter": repr(fmt.delimiter),
        "decimal": repr(fmt.decimal),
        "rows": len(df),
        "cols": len(df.columns),
        "first_col": first_col,
        "first_val": str(df[first_col].iloc[0]) if len(df) > 0 else "EMPTY",
        "last_val": str(df[first_col].iloc[-1]) if len(df) > 0 else "EMPTY",
        "nan_total": int(df.isna().sum().sum()),
        "columns": list(df.columns),
    }
    return df, info


def _print_text_preview(title: str, path: Path, max_lines: int) -> None:
    if not path.is_file():
        print(f"\n=== {title}: NOT FOUND ({path.name}) ===")
        return
    print(f"\n=== {title} ({path.name}, first {max_lines} lines) ===")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines[:max_lines]:
        print(f"  {line}")
    if len(lines) > max_lines:
        print(f"  ... ({len(lines) - max_lines} more lines)")


def main() -> int:
    settings = get_settings()
    raw_dir = settings.raw_dir_path
    preview_lines = settings.audit_preview_lines

    print("=== 1. RAW DIRECTORY INVENTORY ===")
    if not raw_dir.is_dir():
        print(f"ERROR: raw_dir not found: {raw_dir}")
        return 1

    for entry in sorted(raw_dir.iterdir(), key=lambda p: p.name.lower()):
        size_mb = entry.stat().st_size / (1024 * 1024)
        print(f"  {entry.name:<35s} {size_mb:8.3f} MB")

    _print_text_preview("2. DATASET CONFIGURATION", settings.dataset_config_path, preview_lines * 3)
    _print_text_preview("3. README PREVIEW", settings.readme_path, preview_lines)
    _print_text_preview("4. FIXED LEAKAGES REPORT", settings.fixed_leakages_report_path, preview_lines)

    print(f"\n=== 5. NETWORK GRAPH AUDIT ({settings.epanet_inp_file}) ===")
    graph, meta = load_network_graph(
        settings.epanet_inp_path,
        min_non_pipe_length_m=settings.min_non_pipe_link_length_m,
        forbidden_patterns=settings.forbidden_patterns_list,
    )
    for key in [
        "inp_file",
        "num_nodes",
        "num_edges",
        "node_counts",
        "link_counts",
        "total_links_in_inp",
        "parallel_edges_count",
        "parallel_edges",
        "total_pipe_length_km",
        "is_connected",
        "connected_components",
    ]:
        print(f"  {key}: {meta[key]}")

    print("\n=== 6. CSV FILES AUDIT ===")
    csv_files = sorted(raw_dir.glob("*.csv"), key=lambda p: p.name.lower())
    loaded_dfs: dict[str, pd.DataFrame] = {}
    for csv_path in csv_files:
        df, info = _audit_csv_file(csv_path)
        loaded_dfs[csv_path.name] = df
        print(
            f"\n[{info['file']}] sep={info['delimiter']} dec={info['decimal']} "
            f"shape=({info['rows']}, {info['cols']}) NaNs={info['nan_total']}"
        )
        print(f"  col0='{info['first_col']}' range: {info['first_val']} -> {info['last_val']}")
        cols = info["columns"]
        if len(cols) <= 40:
            print(f"  all columns ({len(cols)}): {cols}")
        else:
            print(f"  first 10 cols: {cols[:10]}")
            print(f"  last 5 cols:   {cols[-5:]}")
        print("  sample head(2):")
        print(df.head(2).to_string(index=False))

    print("\n=== 7. SENSOR & LEAKAGE ID CROSS-CHECK AGAINST NOMINAL NETWORK ===")
    graph_nodes = set(graph.nodes)
    inp_links = set(meta["link_to_edge"].keys())

    for pressure_file in [settings.pressures_2018_file, settings.pressures_2019_file]:
        if pressure_file in loaded_dfs:
            sensor_cols = list(loaded_dfs[pressure_file].columns[1:])
            missing = [s for s in sensor_cols if s not in graph_nodes]
            print(
                f"  {pressure_file}: {len(sensor_cols)} pressure sensors | "
                f"matched in graph: {len(sensor_cols) - len(missing)} | missing: {missing}"
            )

    for fname, df in loaded_dfs.items():
        if fname in {settings.pressures_2018_file, settings.pressures_2019_file}:
            continue
        non_time_cols = list(df.columns[1:])
        matched_nodes = [c for c in non_time_cols if c in graph_nodes]
        matched_links = [c for c in non_time_cols if c in inp_links]
        unmatched = [c for c in non_time_cols if c not in graph_nodes and c not in inp_links]
        print(
            f"  {fname}: {len(non_time_cols)} non-time cols | "
            f"in graph nodes: {len(matched_nodes)} | in EPANET links: {len(matched_links)} | "
            f"other/unmatched: {len(unmatched)} (sample: {unmatched[:10]})"
        )

    print(f"\n=== 8. DAY-1 WNTR {settings.wntr_sanity_check_hours}-HOUR SIMULATION SANITY CHECK ===")
    try:
        sim_report = run_wntr_sanity_check(
            settings.epanet_inp_path,
            duration_hours=settings.wntr_sanity_check_hours,
            forbidden_patterns=settings.forbidden_patterns_list,
        )
        for key, value in sim_report.items():
            print(f"  {key}: {value}")
    except Exception as exc:
        print(f"  WNTR_SIM_STATUS: FAILED ({type(exc).__name__}: {exc})")
        return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
