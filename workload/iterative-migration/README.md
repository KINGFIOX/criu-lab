# Pre-copy checkpoint directories between Kata guests

Run from `workload/iterative-migration/` after [preparing Kata](../../scripts/). This runner reuses the [page-server example's](../live-migration/) guest lifecycle and verification code, but it **does not use a page server**. The source writes each round to disk before transferring it.

The runner removes the `criu-mig` network and the containers named by `SRC` and `DST` (defaults `oe-a-kata` and `oe-b-kata`). Reserve those names and run only one migration at a time.

```sh
python3 iterative_migrate.py       # three pre-dumps
python3 iterative_migrate.py 0     # no pre-copy
TOUCHES=12 python3 iterative_migrate.py 2
```

## What crosses the boundary?

| Phase | Source | Destination |
| --- | --- | --- |
| Pre-dump | Write a round locally, then copy it while `mpc` runs. | Keep each directory and its relative `parent` link. |
| Final dump | Leave the source stopped and copy the final directory, including its page data. | Resolve unchanged pages through earlier rounds. |
| Restore | Keep the original stopped until cleanup. | Check PID, worker count, data integrity, and progress. |

The runner compares page-image byte totals on the two guests and prints the destination parent links. Equal lengths are not a byte-for-byte comparison. For one pre-dump, expect `final -> ../1`. A missing ancestor can make an otherwise complete final directory unusable.

## Interpret the counters

`scanned` counts pages examined, `skipped from parent` identifies pages available from earlier images, and `written` counts pages emitted this round. In one run the final dump skipped 903 parent pages and wrote 873 pages. These figures vary with workload and scheduling. Compare a zero-round run with a multi-round run at the same `WORKERS` and `TOUCHES` settings.

The downtime total excludes earlier copies. More rounds can reduce the final copy without reducing total traffic. If the workload dirties memory quickly, additional rounds may offer little benefit.
