# End-to-end tests for ckptd in Kata Containers

Run from `ckptd/` on a [Kata test host](../../../scripts/). Use Python 3.12+, pytest, Docker, KVM, and a CRIU-capable guest kernel. Initialize the pinned submodule before the first build. Building requires Git and access to the openEuler package repositories. You do not need CRIU or protobuf on the host.

```sh
python3 -m pip install -e '.[test]'
python3 -m pytest -q                          # unit tests; no Docker access
python3 -m pytest --e2e -v -rs                # unit and E2E tests
python3 -m pytest --e2e tests/e2e -v -rs      # E2E only
python3 -m pytest --e2e -k transfer -s        # one scenario with live output
```

The `e2e` marker selects tests; `--e2e` authorizes starting guests. Without the flag, the tests are collected but skipped. With it, setup failures fail the suite. Use `-k periodic`, `-k rollback`, `-k transfer`, or `-k bench` to select a scenario. The six benchmark cases share one CLI run, even if only one result is selected.

The [session fixture](conftest.py) builds `criu-lab:ckptd` from the submodule's committed sources and `mpc.c`. The [Dockerfile](Dockerfile) builds CRIU with LZ4 and includes the matching `crit` and Python bindings. Use `--e2e --rebuild-kata` after changing image inputs. Each guest receives the current [ckptd package](../../ckptd/) and [guest driver](guest.py) at startup, so edits to Python code do not require a rebuild.

Each test runs with `--network none`, no host mounts, and elevated privileges inside the guest. Use only trusted code on a dedicated test host. With `-s`, pytest shows each guest command, checks its exit status, and removes the guests on exit. The Docker image is cached; checkpoints and the benchmark CSV live only in the guests. Capture stdout if you want to keep the results.

## 1. `periodic`: why are four checkpoints kept when the limit is two?

The guest runs two [mpc](../../../workload/mpc/) workers and checkpoints the same supervisor four times. It then takes one more snapshot in a second CLI invocation so you can inspect the store at the retention boundary. The following commands are excerpts from **inside the guest**. `$pid` denotes the supervisor PID printed by the runner.

```sh
python3 -m ckptd run --criu-src /lab/tools --root /lab/store --pid "$pid" \
  --rounds 4 --interval 0.5 --keep-last 2 --max-depth 3
python3 -m ckptd list --root /lab/store
```

| After | Newest two | Other required images | Reason |
| --- | --- | --- | --- |
| Round 4 | 4, 3 | 2, 1 | 4 was merged automatically, but 3 still depends on 2 and 1. |
| Round 5 | 5, 4 | None | 5 points to 4, which no longer needs an ancestor. |

The runner checks the checkpoint metadata and parent links, kills the original process tree, and runs `restore` without a selector. It verifies that checkpoint 5 produced the original PID and that both workers pass their integrity checks and advance between two reports.

## 2. `rollback`: select by time or sequence

After three snapshots, the driver computes a UTC cutoff halfway between the creation times of snapshots 2 and 3. It uses the full timestamps from the store because the human-readable list rounds down to seconds.

```sh
python3 -m ckptd restore --criu-src /lab/tools --root /lab/store --before "$cutoff"
python3 -m ckptd restore --criu-src /lab/tools --root /lab/store --seq 1
```

The first command must restore snapshot 2. The driver stops that tree before the second command reuses the PID. Both workers must report lower initial generations at snapshot 1 than at snapshot 2, then continue running. This is process rollback, not rollback of external files or client requests.

## 3. `transfer`: recover on another kernel without copying the parent chain

```sh
python3 -m ckptd merge --criu-src /lab/tools --root /lab/store --seq 3
```

The source starts with `3 -> 2 -> 1`. The runner checks that 3 becomes `merged` with no parent, stops the workload, and transfers **only** `000003/` through the host using tar. The destination has a different boot ID and the same application files. Its store must contain exactly one checkpoint. A real restore, followed by two successful worker reports, verifies that the missing ancestors are not needed.

This is offline recovery from a merged image, not `ckptd migrate`, SSH replication, or live page streaming. For that last case see [page-server migration](../../../workload/live-migration/).

## 4. `bench`: compare six checkpoint strategies

```sh
python3 -m ckptd bench --criu-src /lab/tools --binary /usr/local/bin/mpc \
  --workers 2 --mib 8 --touches 12 --pause 0.5 --repeat 1 \
  --workdir /lab/bench --out /lab/results.csv
```

The runner probes `process_vm_readv` first. If the guest returns `ENOSYS`, it prints `SKIP predump-read` and adds `--skip predump-read` to the command above. Pytest reports that case as skipped. The five other strategies must still pass. To run all six, boot a guest built with `CONFIG_CROSS_MEMORY_ATTACH=y`. The [kernel build script](../../../scripts/kata-kernel.sh) enables that option for future builds; running the examples does not replace your guest kernel.

The guest prints CSV rows for plain dump, compressed dump, splice pre-dump, read pre-dump, three splice pre-dumps, and three leave-running snapshots followed by a final dump. Every row must report `verdict=PASS` and `continuity=True`.

`frozen_us` describes the final round, `pages_written` sums all rounds, `image_bytes` counts the image tree, and `restore_ms` measures the restore call. A single repeat checks functionality; it does not establish a performance ranking.
