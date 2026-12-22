# Five uses for a process checkpoint

Run from `workload/usage-scenarios/` after [preparing Kata](../../scripts/). The controller creates disposable guests with networking disabled and no host directory mounts. It removes them by container ID. These tests restore a process inside a guest, not the guest itself.

```sh
python3 run.py          # run all five
python3 run.py clone    # run one scenario
```

[worker.py](worker.py) generates a random marker at startup, builds a table of squares, and takes its initial value from `table[10]`. It never reloads the value or marker from disk. [run.py](run.py) sends commands through files and removes each reply after reading it. The output columns are guest ID, operation, PID, startup marker, and value. These excerpts come from one run; identifiers vary.

## 1. `rollback`: what survives a crash?

Dump at 100 with `--leave-running`. Let the original acknowledge an increment, send `SIGKILL`, wait for the PID to disappear, then restore.

```text
4d20dc08 reply 1002 96ead1841d95a7b2 100
4d20dc08 add 1002 96ead1841d95a7b2 101
4d20dc08 get 1002 96ead1841d95a7b2 100
4d20dc08 add 1002 96ead1841d95a7b2 101
```

The acknowledged increment is gone. Restoring the worker cannot retract the reply a client already received.

## 2. `clone`: reuse initialized state

Restore the same checkpoint in two guests with distinct boot IDs. Increment A, read B, then increment both.

```text
61fb2829 add 1002 54fe9e7d86672c8d 101
4187a515 get 1002 54fe9e7d86672c8d 100
61fb2829 add 1002 54fe9e7d86672c8d 102
4187a515 add 1002 54fe9e7d86672c8d 101
```

The copies share a startup marker but not subsequent writes. Reassign identifiers that need to be unique before serving real traffic. This test checks state reuse, not startup speed.

## 3. `reboot`: replace the guest

The controller holds the checkpoint archive in host memory, removes the source guest, and only then starts the destination.

```text
d4c1fc83 add 1002 22bc158f7fb004a2 101
source removed, checkpoint bytes: 9134080
b485a58f get 1002 22bc158f7fb004a2 101
b485a58f add 1002 22bc158f7fb004a2 102
```

The new guest supplies matching binaries and libraries. The host stays up: surviving a host reboot would require durable storage for the archive.

## 4. `hang`: reproduce a blocked read

The worker owns both ends of an empty pipe. No writer produces data, but the open write end prevents EOF. The controller checks the x86-64 syscall arguments and both descriptor links before and after restore.

```text
pid=1002 read(3, ..., 1) blocked on pipe:[1164], writer=4
pid=1002 read(3, ..., 1) blocked on pipe:[1642], writer=4
```

The pipe inode changes, but the same read blocks. Writing one byte through the restored write end releases the request. The worker returns 100 and accepts another increment. Restoring the process did not fix the hang.

## 5. `upgrade`: try a changed library without stopping the original

The worker loads a private copy of `libm.so.6` named `math.so`. In a second guest, append one byte to the copy and attempt a restore. The expected result is a size error. Restore the original file, retry, and call `sqrt`.

```text
File var/tmp/demo/math.so has bad size 899457 (expect 899456)
66df9a6d sqrt 1002 fa260c2c3fd2d68c 10
2eeacd0b get 1002 fa260c2c3fd2d68c 100
```

The trial returns 10 while the source still reports 100. This checks one detectable incompatibility, not the ABI compatibility of two same-size libraries.
