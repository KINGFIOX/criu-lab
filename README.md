# criu-lab

Checkpoint a running Linux process, restore it, and check what survived. This repository pairs small, observable workloads with `ckptd`, a Python tool for periodic checkpoints, retention, and migration. The Kata Containers examples run CRIU **inside** each guest. They move process state, not a virtual machine snapshot.

## Start with a pipe

From the repository root on Linux, run this example with a C compiler. It needs neither root privileges nor a CRIU build.

```sh
cc -O2 -Wall -Wextra workload/fd-passing/fdpass.c -o workload/fd-passing/fdpass
./workload/fd-passing/fdpass
```

The parent sends a pipe descriptor over a UNIX socket. The child writes `hello` through the descriptor it receives. Look for `hello` in the parent's output, not a particular descriptor number.

## Choose an experiment

| Question | Example | What to check |
| --- | --- | --- |
| Can a process pass an open file to another process? | [Descriptor passing](workload/fd-passing/) | The parent reads the child's message. |
| Can a restored process write to a different file? | [Regular file replacement](workload/inherit-fd/) | Only the new log grows. |
| Can a writer resume with a new reader? | [Pipe replacement via pycriu](workload/pipe-inherit/) | The sequence continues without a gap. |
| Does an established connection survive? | [TCP pair](workload/tcp-pair/) | Traffic resumes after a single accept. |
| How can a task report its own signal disposition? | [Signal handler inspection](workload/parasite-sigaction/) | The reported handler still runs. |
| How do we detect a bad restore? | [Multiprocess checker](workload/mpc/) | Worker reports agree and generations advance. |
| How does `ckptd` manage a checkpoint chain? | [ckptd E2E tests](ckptd/tests/e2e/) | Inspect retention, select a restore point, transfer a merged image, or benchmark supported methods. |
| What can a checkpoint do besides migration? | [Five Kata scenarios](workload/usage-scenarios/) | Roll back, clone, rebuild, reproduce a hang, or test a library change. |
| What changes when pages travel over TCP? | [Page server](workload/live-migration/) vs. [directory copies](workload/iterative-migration/) | Compare where pages land and what moves during downtime. |

## Build and test

Use a disposable Linux environment for privileged examples. Checkpoints can include application data and credentials. Keep image directories private and restore only trusted images. A process checkpoint does not undo writes to external storage or messages already delivered to clients.

The [Kata setup guide](scripts/) covers KVM, Docker, guest kernels, and the shared openEuler image. For host-side CRIU experiments, initialize the pinned submodule and install its build dependencies. On Debian-based systems, review the dependency script before running it:

```sh
git submodule update --init --recursive
(cd criu && sudo ./contrib/dependencies/apt-packages.sh && make -j"$(nproc)")
sudo ./criu/criu/criu check
make -C workload/mpc
```

Building the submodule does not install a system-wide `criu`. Each example specifies which binary or binding it uses. Commands in this README start at the repository root; each example README states its working directory.

### Periodic checkpoints

[ckptd](ckptd/) keeps recent checkpoints and the ancestors they still need. It uses `crit merge` from the pinned tree to make a checkpoint independent of its memory-image parents. Its unit tests do not need a running VM:

```sh
(cd ckptd && python3 -m pytest -q)
(cd ckptd && python3 -m pytest --e2e tests/e2e -v -rs)
```

To exercise the merge implementation after building the submodule:

```sh
(cd criu && PYTHONPATH=lib:crit python3 test/others/crit/crit_merge_tests.py)
(cd criu/test/others/mem-snap && sudo ./run-snap-merge.sh)
```

For openEuler packages, see [Building RPMs](rpm/).
