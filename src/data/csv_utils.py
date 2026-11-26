"""Dialect-aware CSV utilities for BattLeDIM 2020 files (handles sparse leading-zero CSVs)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src.config import get_settings

_EURO_DECIMAL_RE = re.compile(r"^-?\d+,\d+$")
_DOT_DECIMAL_RE = re.compile(r"^-?\d+\.\d+$")


@dataclass(frozen=True)
class CsvFormat:
    delimiter: str
    decimal: str


def detect_csv_format(
    csv_path: Path,
    max_scan_lines: int | None = None,
    min_decimal_hits: int | None = None,
) -> CsvFormat:
    """Detect delimiter (;, \\t, ,) and decimal mark (. vs ,), scanning past leading-zero rows."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    settings = get_settings()
    scan_limit = (
        int(max_scan_lines) if max_scan_lines is not None else settings.csv_dialect_max_scan_lines
    )
    hit_target = (
        int(min_decimal_hits)
        if min_decimal_hits is not None
        else settings.csv_dialect_min_decimal_hits
    )

    header: str | None = None
    delimiter = ","
    euro_hits = 0
    dot_hits = 0
    lines_scanned = 0

    with csv_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        for raw_line in fh:
            stripped = raw_line.strip()
            if not stripped:
                continue

            if header is None:
                header = stripped
                candidates = [";", "\t", ","]
                delimiter = max(candidates, key=lambda sep: header.count(sep))
                if header.count(delimiter) == 0:
                    delimiter = ","
                continue

            lines_scanned += 1
            tokens = [tok.strip().strip('"').strip("'") for tok in stripped.split(delimiter)]
            for tok in tokens[1:]:
                if _EURO_DECIMAL_RE.match(tok):
                    euro_hits += 1
                elif _DOT_DECIMAL_RE.match(tok):
                    dot_hits += 1

            if (euro_hits + dot_hits) >= hit_target or lines_scanned >= scan_limit:
                break

    if header is None:
        raise ValueError(f"CSV file is empty: {csv_path}")

    decimal = "," if (delimiter != "," and euro_hits > dot_hits) else "."
    return CsvFormat(delimiter=delimiter, decimal=decimal)


def read_battledim_csv(
    csv_path: Path,
    nrows: int | None = None,
) -> tuple[pd.DataFrame, CsvFormat]:
    """Read a BattLeDIM CSV using auto-detected delimiter and decimal mark with low_memory=False."""
    fmt = detect_csv_format(csv_path)
    df = pd.read_csv(
        csv_path,
        sep=fmt.delimiter,
        decimal=fmt.decimal,
        nrows=nrows,
        encoding="utf-8-sig",
        low_memory=False,
    )
    df.columns = [str(col).strip() for col in df.columns]
    return df, fmt
