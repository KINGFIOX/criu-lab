# CRIU Incremental Checkpoint Consolidation Report

This directory is self-contained for building the PDF report and reproducing the paired THP statistics.

## Build the PDF

Run `make` inside this directory to produce `build/Thesis.pdf` from `Thesis.tex`. All intermediate build artifacts are placed in `build/`. Run `make clean` to remove generated files.

Requirements:
- XeLaTeX and BibTeX (TeX Live with `pgfplots`, `tikz`, `tcolorbox`, `listings`, `booktabs`, `tabularx`)
- Noto CJK fonts and DejaVu Sans Mono
- No CRIU runtime or parent repository directory is required to compile the report.

## Structure

- `Thesis.tex`: main document entry point
- `Tex/`: chapter sources (`abstract`, `intro`, `criu`, `merge`, `ckptd`, `evaluation`, `conclusion`, `reproduce`, `layout`)
- `Biblio/ref.bib`: BibTeX bibliography
- `Style/`: UCAS thesis class and styling macros
- `Data/pair*-*.log`: 10 unmodified raw logs from the 5 paired THP experiments across 5 independent Kata guests
- `Data/summary.py`: standard-library Python script that verifies all 10 logs and prints per-run values, group min/median/max, and paired differences

## Reproduce Paired Statistics

Run from this directory (requires Python 3, standard library only):

```bash
python3 Data/summary.py
```

The script checks that the 5 pairs come from 5 distinct guest `boot_id`s, that each run recorded 4 checkpoint rounds, and that post-merge restoration passed two consecutive self-checks with strictly increasing worker `generation` counters before printing summary statistics.
