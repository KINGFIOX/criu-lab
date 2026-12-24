# CRIU lab report

Run `make` in this directory to produce `build/Thesis.pdf` from `Thesis.tex`. All intermediate files go into `build/`. Run `make clean` to remove the generated files. The build uses XeLaTeX, BibTeX, the included UCAS template, Noto CJK and DejaVu Sans Mono. No experiment runtime is needed to compile the report.

Chapters are in `Tex/`. Run `python3 Data/summary.py` to reproduce the paired statistics from the included logs. The columns are pair, THP disable flag, anonymous huge pages (KiB), written pages, skipped pages, reuse (%), freeze (ms), chain, leaf and merged sizes (MiB), merge time (ms), and space reduction (%).

With the CRIU Python bindings built, run `/usr/bin/python3 Data/exhaust.py ../criu` for the bounded merge test. The Kata collection script requires the project test environment and writes logs beside itself. Copy `Data/` to a separate directory before collecting new samples to preserve the original measurements. Pass the absolute path to the repository as the argument to `collect.py`.
