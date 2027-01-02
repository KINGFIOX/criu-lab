# ckptd: periodic process checkpoints

The [Kata E2E tests](tests/e2e/) run the CLI in disposable VMs. These tests require Python 3.12+ and an explicit `--e2e` flag.

Run these commands from `ckptd/` with Python 3.8 or later. The unit tests use the standard library. Checkpoint operations need a [built CRIU tree](../README.md#build-and-test), a kernel that supports checkpoint/restore, and the Python dependencies for `crit` available to the interpreter running `ckptd`.

```sh
python3 -m ckptd --help
python3 -m pip install -e '.[test]'
python3 -m pytest -q
python3 -m pytest --e2e tests/e2e -v -rs
```

## Checkpoint and restore a process tree

Use a dedicated test VM. In one shell, start [mpc](../workload/mpc/) in a new session and record the supervisor PID. The working directory must remain available during restore.

```sh
make -C ../workload/mpc
lab=$(mktemp -d)
setsid --fork sh -c 'echo $$ > "$1/pid"; exec ../workload/mpc/mpc 2 8 12 "$1/status"' sh "$lab" </dev/null >/dev/null 2>&1
sleep 1
pid=$(cat "$lab/pid")
kill -USR1 "$pid"
sleep 1
cat "$lab/status"
```

Take five snapshots without stopping the application permanently. Use a fresh store per run: the parent selection checks the PID, which the kernel can reuse.

```sh
sudo python3 -m ckptd run --criu-src ../criu --root "$lab/store" --pid "$pid" \
  --interval 3 --rounds 5 --keep-last 2 --max-depth 3
sudo python3 -m ckptd list --root "$lab/store"
```

`--keep-last 2` protects the two newest snapshots **and their dependencies**. With a maximum chain length of three, snapshot 4 becomes standalone. Snapshot 3 still needs 2 and 1. Once 5 and 4 are the retained pair, those older directories can be removed. `restorable=True` checks store metadata and links; it does not test kernel or filesystem compatibility.

After confirming the checkpoints exist, stop the original supervisor. Wait for its PID to disappear before restoring. Do not start another copy of `mpc`.

```sh
kill -TERM "$pid"
while kill -0 "$pid" 2>/dev/null; do sleep 0.1; done
sudo python3 -m ckptd restore --criu-src ../criu --root "$lab/store"
```

Use the PID printed by `restore` to request two fresh reports as described in the [workload guide](../workload/mpc/). Check `verdict PASS` and increasing generations, then send `SIGTERM` to the restored supervisor. Remove the private store when it is no longer needed.

## Select, merge, or move a checkpoint

- `restore` picks the newest eligible checkpoint. Add `--seq N` for an exact sequence or `--before TIMESTAMP` for an inclusive ISO 8601 cutoff.
- `merge --criu-src ../criu --root "$lab/store" --seq N` replaces that checkpoint with a standalone image. It does not rewrite every other checkpoint. The recorded dump statistics exclude merge time.
- `run --replicate-to HOST --replica-root PATH` mirrors snapshots to a remote store. Use a dedicated destination and configure SSH and rsync first.
- `migrate` supports `cold`, `precopy`, `lazy`, and `checkpoint`. It expects the `mpc` status protocol and a separately configured remote host. Unlike the Kata examples, it does not provision guests.
- `bench` starts its own workers and writes CSV results for plain and compressed dumps, pre-dumps, and repeated snapshots. Use `python3 -m ckptd bench --help` for the required binary and output options. All mechanisms run by default; `--skip predump-read` omits the read-based pre-dump on kernels without `process_vm_readv`.

See [daemon.py](ckptd/daemon.py) for the snapshot loop, [policy.py](ckptd/policy.py) for retention, and [store.py](ckptd/store.py) for the on-disk layout.

### Reusing a checkpoint migration destination

Use a fresh, dedicated `--remote-root` for `migrate --mode checkpoint` and
avoid concurrent writers. Before copying, migration checks the destination
and staging names for every ancestor and the final checkpoint. An existing
entry, including a dangling symlink, stops migration before the final dump.

Each checkpoint transfers its images and `ckptd.json` into a hidden sibling
directory. Migration renames it into place only after rsync succeeds. The
source keeps running until all ancestors have been published and the final
staging directory has been reserved. If the final dump statistics cannot be
decoded, migration logs a warning and stores empty stats.

An interrupted transfer can leave a hidden `.NNNNNN.partial` directory.
Completed ancestors remain visible. Use a fresh destination for a new migration.
If restore fails after the transfer, the completed destination copy remains
available for inspection and retry. The source publishes its final record
only after remote restore succeeds. Check both hosts before retrying.

Older versions could omit the last `ckptd.json` at the destination. Preserve
that directory and use a fresh store for new snapshots, or recover the
matching metadata from the original source after verifying the images.

## Damaged checkpoint metadata

If checkpoint 3 depends on 2 and `000002/ckptd.json` is missing, unreadable or malformed,
`list` shows the error for 2 and marks both 2 and 3 as `restorable=False`.
The default restore and `--before` can still select an eligible independent
checkpoint 1. An explicit `--seq 2` or `--seq 3` fails without invoking CRIU.
Check the reported sequence when restoring after a failure.

The recorded parent must be an earlier checkpoint. The child's `parent` symlink
must use the direct relative path that ckptd writes, such as `../000002` when
the parent is checkpoint 2. Absolute links and detours through other directories are
rejected because relocation or pruning can break them. A standalone checkpoint
must have no parent link. Manual merge checks the selected chain before calling CRIT.
Operations that need the full inventory, including periodic retention and
removal, stop on a missing or malformed record or a parent mismatch to avoid
discarding an unknown dependency. These checks do not validate image contents
or repair metadata.

Run the isolated regression tests on Linux from this directory:

```sh
python3 -m unittest discover -s tests -v
```
