#!/usr/bin/env python3
"""Reproduce paired THP statistics from the ten included Kata guest logs.

This script uses only the Python standard library and reads pair*-*.log files
located in the same directory as the script itself.
"""

import json
import statistics as st
from pathlib import Path

COLUMNS = (
    "pair",
    "thp_disable",
    "anon_huge_kib",
    "pages_written",
    "pages_skipped_parent",
    "reuse_pct",
    "frozen_ms",
    "chain_mib",
    "leaf_mib",
    "merged_mib",
    "merge_ms",
    "space_reduction_pct",
)

METRIC_LABELS = (
    ("anon_huge_kib", "AnonHugePages (KiB)"),
    ("pages_written", "Final pages_written"),
    ("pages_skipped_parent", "Final pages_skipped_parent"),
    ("reuse_pct", "Reuse rate (%)"),
    ("frozen_ms", "Final frozen_time (ms)"),
    ("chain_mib", "4-layer chain size (MiB)"),
    ("leaf_mib", "Leaf size (MiB)"),
    ("merged_mib", "Merged size (MiB)"),
    ("merge_ms", "Merge time (ms)"),
    ("space_reduction_pct", "Full-chain space reduction (%)"),
)


def load_records(data_dir: Path):
    by_pair = {}
    boots = {}
    for path in sorted(data_dir.glob("pair*-*.log")):
        lines = path.read_text().splitlines()
        boot_id = lines[0].split()[0]
        payload = json.loads(next(line for line in lines if line.startswith("{")))
        rep = int(payload["rep"])
        disable = int(payload["disable"])

        assert disable in (0, 1), f"unexpected disable flag in {path}"
        assert boots.setdefault(rep, boot_id) == boot_id, f"boot_id mismatch for pair {rep}"
        assert len(payload["rows"]) == 4, f"expected 4 checkpoint rounds in {path}"
        assert payload["a"]["verdict"] == "PASS" and payload["b"]["verdict"] == "PASS"
        gen_a = payload["a"]["generations"]
        gen_b = payload["b"]["generations"]
        assert len(gen_a) == len(gen_b) == 2 and all(x < y for x, y in zip(gen_a, gen_b))

        w, h, frozen_us, leaf_bytes = payload["rows"][-1]
        chain_bytes = sum(r[3] for r in payload["rows"])
        merged_bytes = payload["size"]
        row = {
            "pair": rep,
            "thp_disable": disable,
            "anon_huge_kib": payload["huge"],
            "pages_written": w,
            "pages_skipped_parent": h,
            "reuse_pct": 100.0 * h / (h + w),
            "frozen_ms": frozen_us / 1000.0,
            "chain_mib": chain_bytes / (2**20),
            "leaf_mib": leaf_bytes / (2**20),
            "merged_mib": merged_bytes / (2**20),
            "merge_ms": payload["ms"],
            "space_reduction_pct": 100.0 * (1.0 - merged_bytes / chain_bytes),
        }
        assert (rep, disable) not in by_pair, f"duplicate (pair, disable)={(rep, disable)}"
        by_pair[(rep, disable)] = row

    pair_ids = sorted({rep for rep, _ in by_pair})
    assert len(pair_ids) == 5, f"expected 5 pairs, got {len(pair_ids)}"
    assert len(set(boots.values())) == 5, "expected 5 distinct guest boot_ids"
    for rep in pair_ids:
        assert (rep, 0) in by_pair and (rep, 1) in by_pair
    return pair_ids, by_pair


def main():
    pair_ids, by_pair = load_records(Path(__file__).parent)

    print("Per-run measurements:")
    print("\t".join(COLUMNS))
    for rep in pair_ids:
        for disable in (0, 1):
            row = by_pair[(rep, disable)]
            vals = [
                str(row[c]) if isinstance(row[c], int) else f"{row[c]:.3f}"
                for c in COLUMNS
            ]
            print("\t".join(vals))

    for disable, title in ((0, "Default THP (disable=0)"), (1, "Disabled THP (disable=1)")):
        print(f"\nSummary — {title} [min / median / max]:")
        group = [by_pair[(rep, disable)] for rep in pair_ids]
        for key, label in METRIC_LABELS:
            vals = [r[key] for r in group]
            lo, med, hi = min(vals), st.median(vals), max(vals)
            print(f"  {label:32s}: {lo:.3f} / {med:.3f} / {hi:.3f}")

    print("\nPaired differences (disabled - default), median across 5 pairs:")
    for key, label in (
        ("pages_written", "Final pages_written"),
        ("frozen_ms", "Final frozen_time (ms)"),
        ("merge_ms", "Merge time (ms)"),
    ):
        diffs = [by_pair[(rep, 1)][key] - by_pair[(rep, 0)][key] for rep in pair_ids]
        print(f"  {label:32s}: {st.median(diffs):+.3f}  (per-pair: {[round(d, 3) for d in diffs]})")


if __name__ == "__main__":
    main()
