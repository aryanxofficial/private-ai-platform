"""CLI: ``python -m autosphere.data --out var/seed [--seed N]``."""

from __future__ import annotations

import argparse
from pathlib import Path

from autosphere.data.generate import DEFAULT_SEED, generate, write_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate AutoSphere synthetic data as CSV.")
    parser.add_argument("--out", type=Path, required=True, help="output directory")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    manifest = write_dataset(generate(args.seed), args.out, args.seed)
    for table, info in manifest["tables"].items():
        print(f"{table:28s} {info['rows']:>6d} rows")


if __name__ == "__main__":
    main()
