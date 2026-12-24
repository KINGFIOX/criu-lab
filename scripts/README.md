# Prepare Kata Containers for CRIU

Run commands from the repository root. Use an x86-64 Linux test host with KVM, Docker, Git, Python 3.12 or later, and the Kata runtime-rs QEMU shim available to Docker. Nested guests need hardware virtualization exposed to the host running Docker.

```sh
test -r /dev/kvm && test -w /dev/kvm
command -v containerd-shim-kata-v2
docker version
git submodule update --init --recursive
```

## Check the guest kernel first

A working host kernel does not guarantee that the guest supports CRIU. Inspect the configuration shipped with your Kata installation before rebuilding anything.

| Kernel option | Why it matters |
| --- | --- |
| `CHECKPOINT_RESTORE`, `PROC_CHILDREN` | Process-tree enumeration and restoring specific PIDs |
| `MEM_SOFT_DIRTY` | Tracking pages written between pre-copy rounds |
| `CROSS_MEMORY_ATTACH` | `process_vm_readv` for the `predump-read` benchmark |
| `KCMP` | Identifying shared kernel resources |
| `UNIX_DIAG`, `INET_DIAG`, `INET_TCP_DIAG`, `INET_UDP_DIAG`, `NETLINK_DIAG` | Inspecting sockets |
| `USERFAULTFD` | Demand paging for lazy restore; not required by the pre-copy demos |
| `TRANSPARENT_HUGEPAGE` | Huge-page support; the migration launcher disables THP for the test workload |

**Review [kata-kernel.sh](kata-kernel.sh) before running it.** It checks the required options after `olddefconfig`, builds a kernel with the `-criu-cma` suffix, and installs the kernel and its config with `sudo`. It changes only the `kernel` entry in the system-wide runtime-rs override, using the shipped QEMU template if no override exists. New guests use the new kernel; running guests are unaffected. To roll back, point `kernel` to the previous image and recreate the guest.

The script expects the static Kata layout, a matching `config-$VERSION-211`, the runtime-rs QEMU template, `curl`, `tar`, XZ, and Linux kernel build dependencies. The defaults target Linux 6.18.62. Set `KATA` to the installation prefix if needed. Use a separate build directory:

```sh
WORK=$(mktemp -d) sh scripts/kata-kernel.sh
```

## Start an isolated test

```sh
python3 workload/usage-scenarios/run.py rollback
```

The runner reuses `criu-lab:openeuler` if present. Otherwise it stages the committed CRIU sources, `mpc.c`, and the [Dockerfile](Dockerfile) in a temporary build context. A plain `docker build` from this directory lacks those inputs. A cached image does not pick up source changes automatically.

The examples select `io.containerd.kata.v2` explicitly. They use `--init` to reap children and relax capability, seccomp, AppArmor, and system-path restrictions inside the test environment. Do not use these settings for untrusted workloads. `--privileged` is not required.

## Troubleshooting

- Missing `task/<tid>/children` or disabled dirty tracking: verify the **guest** configuration and recreate the guest after changing it.
- `Can't fork ... File exists`: check whether a process or zombie already owns the requested PID in the destination namespace.
- Page-server connection failures: check the guest IP and bridge connectivity. The launcher uses the address reported by Docker rather than relying on guest DNS.
- The migration examples own the `criu-mig` network and remove containers named by `SRC` and `DST` before and after a run. Reserve those names and run one migration at a time.
