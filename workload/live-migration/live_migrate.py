#!/usr/bin/env python3
"""Live migration between two Kata Containers VMs over criu page-server.

Starts two throwaway Kata VMs from an openEuler image. Each round starts
`criu page-server` on DST, then runs pre-dump/dump on SRC with --page-server
so memory pages stream into DST's image directory. Only the small non-memory
images of the final round are copied afterwards.
"""
from __future__ import annotations

import argparse
import io
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator

PR_SET_THP_DISABLE = 41
EXEC_WITHOUT_THP = (
    "import ctypes, os, sys; "
    f"ctypes.CDLL(None).prctl({PR_SET_THP_DISABLE}, 1, 0, 0, 0); "
    "os.execv(sys.argv[1], sys.argv[1:])"
)
COUNT_FILES = (
    "import os, sys; "
    "files = [e for e in os.scandir(sys.argv[1]) if e.is_file(follow_symlinks=False)]; "
    "print(len(files), sum(e.stat().st_size for e in files))"
)

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
IMAGE = "criu-lab:openeuler"
NETWORK = "criu-mig"
KATA_RUN_FLAGS = (
    "--runtime", "io.containerd.kata.v2", "--init",
    "--cap-add", "ALL",
    "--security-opt", "seccomp=unconfined",
    "--security-opt", "apparmor=unconfined",
    "--security-opt", "systempaths=unconfined",
)


@dataclass(frozen=True)
class Config:
    criu: str
    mpc: str
    src: str
    dst: str
    dst_addr: str
    port: int
    status: str
    imgdir: str
    workers: int
    touches: int
    rounds: int


def quote(*argv: str | int) -> str:
    return " ".join(shlex.quote(str(arg)) for arg in argv)


def run_local(argv: list[str], check: bool = True) -> str:
    result = subprocess.run(argv, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"{quote(*argv)}\n{result.stderr.strip()}")
    return result.stdout


@dataclass(frozen=True)
class KataNode:
    name: str

    def shell(self, command: str, check: bool = True) -> str:
        return run_local(["docker", "exec", self.name, "sh", "-c", command], check=check)

    def run(self, *argv: str | int, check: bool = True) -> str:
        return self.shell(quote(*argv), check=check)

    def push_dir(self, path: str, dst: KataNode, *tar_options: str) -> None:
        archive = subprocess.run(
            ["docker", "exec", self.name, "tar", "-C", path, *tar_options, "-cf", "-", "."],
            capture_output=True,
        )
        writer = subprocess.run(
            ["docker", "exec", "-i", dst.name, "tar", "-C", path, "-xf", "-"],
            input=archive.stdout, capture_output=True,
        )
        if archive.returncode or writer.returncode:
            raise RuntimeError(f"{self.name} -> {dst.name}: tar copy of {path} failed\n{writer.stderr}")


@dataclass(frozen=True)
class Status:
    supervisor: int
    generations: list[int]
    verdict: str


@dataclass(frozen=True)
class Downtime:
    dump_ms: int
    copy_ms: int
    restore_ms: int

    @property
    def total_ms(self) -> int:
        return self.dump_ms + self.copy_ms + self.restore_ms


def parse_config() -> Config:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rounds", nargs="?", type=int, default=2,
                        help="pre-dump rounds before the final dump (0 = single dump)")
    rounds = parser.parse_args().rounds
    env = os.environ.get
    return Config(
        criu=env("CRIU", "/usr/local/sbin/criu"),
        mpc=env("MPC", "/usr/local/bin/mpc"),
        src=env("SRC", "oe-a-kata"),
        dst=env("DST", "oe-b-kata"),
        dst_addr=env("DST_ADDR", ""),
        port=int(env("PORT", "27027")),
        status=env("STATUS", "/var/tmp/mpc.status"),
        imgdir=env("IMGDIR", "/var/tmp/mig"),
        workers=int(env("WORKERS", "2")),
        touches=int(env("TOUCHES", "2")),
        rounds=rounds,
    )


def stage_build_context(context: Path) -> None:
    criu_tree = subprocess.run(["git", "-C", str(REPO / "criu"), "archive", "HEAD"],
                               capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(criu_tree)) as tree:
        tree.extractall(context / "criu", filter="tar")
    shutil.copy(REPO / "scripts" / "Dockerfile", context / "Dockerfile")
    shutil.copy(REPO / "workload" / "mpc" / "mpc.c", context / "mpc.c")


def ensure_image() -> None:
    present = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True)
    if present.returncode == 0:
        return
    print(f"building {IMAGE} ...", flush=True)
    with tempfile.TemporaryDirectory() as context:
        stage_build_context(Path(context))
        built = subprocess.run(["docker", "build", "-t", IMAGE, context],
                               capture_output=True, text=True)
    if built.returncode:
        raise RuntimeError(f"docker build failed\n{built.stderr[-2000:]}")


def remove_lab(config: Config) -> None:
    subprocess.run(["docker", "rm", "-f", config.src, config.dst], capture_output=True)
    subprocess.run(["docker", "network", "rm", NETWORK], capture_output=True)


def start_node(name: str) -> KataNode:
    run_local(["docker", "run", "-d", "--name", name, "--hostname", name.removesuffix("-kata"),
               "--network", NETWORK, *KATA_RUN_FLAGS, IMAGE, "sleep", "infinity"])
    return KataNode(name)


def container_ip(name: str) -> str:
    return run_local(["docker", "inspect", "-f",
                      "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name]).strip()


def show_kernel(node: KataNode) -> None:
    release = node.run("uname", "-r").strip()
    boot_id = node.run("cat", "/proc/sys/kernel/random/boot_id").strip()
    print(f"{node.name}: kernel {release}, boot_id {boot_id}")


@contextmanager
def kata_lab(config: Config) -> Iterator[tuple[Config, KataNode, KataNode]]:
    ensure_image()
    remove_lab(config)
    try:
        run_local(["docker", "network", "create", NETWORK])
        src, dst = start_node(config.src), start_node(config.dst)
        for node in (src, dst):
            show_kernel(node)
        yield replace(config, dst_addr=config.dst_addr or container_ip(config.dst)), src, dst
    finally:
        act("Cleanup")
        remove_lab(config)


def now_ms() -> int:
    return time.monotonic_ns() // 1_000_000


def act(title: str) -> None:
    print(f"\n===== {title} =====", flush=True)


def start_workload(src: KataNode, config: Config) -> int:
    detached = quote("setsid", "--fork", "python3", "-c", EXEC_WITHOUT_THP,
                     config.mpc, config.workers, 64, config.touches, config.status)
    src.shell(f"{detached} </dev/null >/dev/null 2>&1")
    time.sleep(2)
    return int(src.run("pgrep", "-o", "-x", "mpc"))


def request_status(node: KataNode, pid: int, config: Config) -> Status:
    node.run("rm", "-f", config.status)
    node.run("kill", "-USR1", pid)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        text = node.run("cat", config.status, check=False)
        if text.rstrip().endswith(("PASS", "FAIL")):
            return parse_status(text)
        time.sleep(0.2)
    raise TimeoutError(f"{node.name}: mpc {pid} did not publish {config.status}")


def parse_status(text: str) -> Status:
    supervisor = 0
    generations: list[int] = []
    verdict = ""
    for fields in (line.split() for line in text.splitlines()):
        if fields[0] == "supervisor":
            supervisor = int(fields[1])
        elif fields[0] == "worker":
            generations.append(int(fields[fields.index("generation") + 1]))
        elif fields[0] == "verdict":
            verdict = fields[1]
    return Status(supervisor, generations, verdict)


def show_status(status: Status) -> None:
    for index, generation in enumerate(status.generations):
        print(f"  worker {index} generation {generation}")
    print(f"  verdict {status.verdict}")


def parent_args(parent: str | None) -> list[str]:
    return ["--prev-images-dir", f"../{parent}"] if parent else []


def transfer_round(src: KataNode, dst: KataNode, config: Config, pid: int,
                   action: str, round_dir: str, parent: str | None) -> None:
    """parent: previous pre-dump
    """
    images = f"{config.imgdir}/{round_dir}"
    for node in (src, dst):
        node.run("mkdir", "-p", images)
    dst.run(config.criu, "page-server", "-D", images, *parent_args(parent),
            "--port", config.port, "-d", "-o", "page-server.log", "-v4")
    leave_stopped = ["--leave-stopped"] if action == "dump" else []
    src.run(config.criu, action, "-t", pid, "-D", images, *parent_args(parent),
            "--track-mem", "--page-server", "--address", config.dst_addr,
            "--port", config.port, *leave_stopped, "-o", "dump.log", "-v4")


def copy_metadata(src: KataNode, dst: KataNode, config: Config) -> str:
    images = f"{config.imgdir}/final"
    files, size = src.run("python3", "-c", COUNT_FILES, images).split()
    src.push_dir(images, dst, "--exclude=./parent")
    return f"  Copied {files} files ({size} bytes)"


def restore(dst: KataNode, config: Config) -> int:
    images = f"{config.imgdir}/final"
    dst.run(config.criu, "restore", "-d", "-D", images, "-o", "restore.log", "-v4",
            "--pidfile", "restore.pid")
    return int(dst.run("cat", f"{images}/restore.pid"))


def pages_bytes(node: KataNode, images: str) -> int:
    return int(node.shell(f"cat {shlex.quote(images)}/pages-*.img 2>/dev/null | wc -c"))


def report_pages(src: KataNode, dst: KataNode, config: Config, round_dirs: list[str]) -> None:
    print(f"{dst.name} pages received over TCP / {src.name} local pages:")
    for round_dir in round_dirs:
        images = f"{config.imgdir}/{round_dir}"
        received = pages_bytes(dst, images)
        left = pages_bytes(src, images)
        print(f"  {round_dir}: {dst.name} received {received} bytes, {src.name} local {left} bytes")
        if left:
            raise AssertionError(f"{src.name}:{images} unexpected local page images")


def verify(before: Status, after: Status, pid: int, restored_pid: int) -> None:
    if restored_pid != pid:
        raise AssertionError(f"pid changed: {pid} -> {restored_pid}")
    if after.verdict != "PASS":
        raise AssertionError(f"verdict {after.verdict}")
    regressed = [i for i, (old, new) in enumerate(zip(before.generations, after.generations))
                 if new <= old]
    if regressed or len(after.generations) != len(before.generations):
        raise AssertionError(f"generation did not continue: {before.generations} -> {after.generations}")


def migrate(config: Config, src: KataNode, dst: KataNode) -> None:
    act(f"1. Start mpc on {src.name}")
    pid = start_workload(src, config)
    print(f"mpc pid={pid}")
    show_status(request_status(src, pid, config))

    act(f"2. Stream {config.rounds} pre-dumps -> {config.dst_addr}:{config.port} (workload running)")
    parent: str | None = None
    round_dirs: list[str] = []
    for index in range(1, config.rounds + 1):
        round_dir = str(index)
        transfer_round(src, dst, config, pid, "pre-dump", round_dir, parent)
        print(f"  pre-dump {index} OK, workload running: generation {request_status(src, pid, config).generations}")
        parent = round_dir
        round_dirs.append(round_dir)
        time.sleep(1)

    before = request_status(src, pid, config)
    act("3. Final dump -> socket (downtime starts)")
    frozen = now_ms()
    transfer_round(src, dst, config, pid, "dump", "final", parent)
    dumped = now_ms()
    round_dirs.append("final")
    alive = src.shell(f"kill -0 {pid} && echo alive", check=False).strip() == "alive"
    print("final dump OK, source process " + ("still present (stopped)" if alive else "gone"))

    act(f"4. Copy metadata only: {src.name}:final -> {dst.name}:final")
    print(copy_metadata(src, dst, config))
    copied = now_ms()

    act(f"5. Restore on {dst.name} (downtime ends)")
    restored_pid = restore(dst, config)
    restored = now_ms()
    src.run("kill", "-9", pid)
    print(f"restore OK, pid={restored_pid} (expected {pid})")

    act("6. Verify continuity")
    after = request_status(dst, restored_pid, config)
    show_status(after)
    report_pages(src, dst, config, round_dirs)
    downtime = Downtime(dumped - frozen, copied - dumped, restored - copied)
    print(f"Downtime: final dump {downtime.dump_ms} ms + metadata copy {downtime.copy_ms} ms"
          f" + restore {downtime.restore_ms} ms = {downtime.total_ms} ms")
    verify(before, after, pid, restored_pid)
    print("PASS")


def main() -> int:
    config = parse_config()
    try:
        with kata_lab(config) as (lab_config, src, dst):
            migrate(lab_config, src, dst)
    except (RuntimeError, AssertionError, TimeoutError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
