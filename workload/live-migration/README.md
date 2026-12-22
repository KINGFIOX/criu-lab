# Stream memory pages to a second Kata guest

Run from `workload/live-migration/` after [preparing Kata](../../scripts/). The runner creates two guests on one Docker host and prints their kernel releases and boot IDs. Different boot IDs distinguish two kernels, not two physical hosts.

**Reserve the names first.** The runner removes the containers selected by `SRC` and `DST` (defaults `oe-a-kata` and `oe-b-kata`) and the `criu-mig` network before and after the run. Do not run migration examples concurrently. Use an isolated host and trusted network: the page stream contains application memory.

```sh
python3 live_migrate.py       # two pre-dumps, then the final dump
python3 live_migrate.py 0     # final dump only
WORKERS=2 TOUCHES=12 python3 live_migrate.py 3
```

## Follow one round

1. The source starts [mpc](../mpc/) and requests a baseline report. Each worker has a 64 MiB mapping. The launcher disables transparent huge pages for this workload to keep dirty-page measurements useful.
2. The destination starts a fresh `criu page-server` for the round. The source sends memory pages directly over TCP. Both ends use the preceding image directory as the parent where applicable. The application continues between pre-dumps.
3. The final dump uses `--leave-stopped`. Only the remaining non-page images need a separate copy. The tar transfer excludes `parent` because the destination page server has already created it.
4. The destination restores the tree. The runner compares the supervisor PID, worker count, generation progress, and `verdict PASS`. It then removes both guests, including the restored workload.

## Read the results

Compare the reported page-image bytes at both ends. Expect page data on the destination and no local page payload on the source. The reported downtime adds final dump, metadata transfer, and restore time. It is a controller-side measurement, not the kernel's frozen-time counter or a client latency measurement.

`PORT` selects the page-server port. `DST_ADDR` overrides the IP discovered through Docker. `CRIU`, `MPC`, `IMGDIR`, and `STATUS` are paths **inside the guests**. To see how transferring complete directories changes the final copy, run the [iterative variant](../iterative-migration/).
