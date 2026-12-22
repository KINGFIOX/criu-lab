# mpc: a self-checking multiprocess workload

Run from `workload/mpc/` on Linux with Make and a C compiler. This first check does not require CRIU.

```sh
make
lab=$(mktemp -d)
./mpc 2 8 12 "$lab/status" &
pid=$!
sleep 1
kill -USR1 "$pid"
sleep 1
cat "$lab/status"
kill -TERM "$pid"
wait "$pid"
```

The arguments are `WORKERS MIB_PER_WORKER TOUCHES_PER_TICK STATUS_PATH`. Here each of two workers has an 8 MiB private mapping and writes to 12 randomly selected pages per tick. The supervisor communicates with workers through pipes. A shared mapping records their progress.

## Read a report

`SIGUSR1` asks the supervisor for a fresh report. Each worker compares the first 64-bit word of each page with its expected value. `mismatched` counts pages that disagree; this is not a checksum of every byte. `generation` counts writes. The `shared` sample can lag the worker report because the supervisor reads it at a different time.

For a restore test, check the supervisor PID, the number of workers, `verdict PASS`, and whether every generation advances across reports. An idle or restarted process can look healthy in a single report. Send `SIGTERM` to the supervisor to shut down the tree.

The shell example above shares the shell's session. For checkpointing, use the [detached launch sequence](../../ckptd/) or the [Kata migration runner](../live-migration/).
