#!/usr/bin/env python3
"""Iterative migration between two Kata Containers VMs.

Pre-dumps write images to SRC's local disk while the workload keeps running;
each round's directory is copied to DST before the next round starts. Only the
final dump freezes the tree, and only its directory is copied inside the
freeze window. DST restores from the final directory, following the parent
chain back through the pre-dump rounds.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "live-migration"))

import live_migrate as lab  # noqa: E402
from live_migrate import Config, Downtime, KataNode, act, now_ms, parent_args, quote  # noqa: E402


def parse_config() -> Config:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rounds", nargs="?", type=int, default=3,
                        help="pre-dump rounds before the final dump")
    rounds = parser.parse_args().rounds
    env = os.environ.get
    return Config(
        criu=env("CRIU", "/usr/local/sbin/criu"),
        mpc=env("MPC", "/usr/local/bin/mpc"),
        src=env("SRC", "oe-a-kata"),
        dst=env("DST", "oe-b-kata"),
        dst_addr="",
        port=0,
        status=env("STATUS", "/var/tmp/mpc.status"),
        imgdir=env("IMGDIR", "/var/tmp/iter"),
        workers=int(env("WORKERS", "2")),
        touches=int(env("TOUCHES", "2")),
        rounds=rounds,
    )


@dataclass(frozen=True)
class PageStats:
    scanned: int
    skipped_parent: int
    written: int


def parse_page_stats(text: str) -> PageStats:
    counts = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.startswith("Memory pages"):
            counts[key] = int(value.split()[0])
    return PageStats(counts["Memory pages scanned"], counts["Memory pages skipped from parent"],
                     counts["Memory pages written"])


def dump_round(src: KataNode, config: Config, pid: int, action: str,
               round_dir: str, parent: str | None) -> PageStats:
    images = f"{config.imgdir}/{round_dir}"
    src.run("mkdir", "-p", images)
    leave_stopped = ["--leave-stopped"] if action == "dump" else []
    report = src.shell(quote(config.criu, action, "-t", pid, "-D", images, *parent_args(parent),
                             "--track-mem", "--display-stats", *leave_stopped,
                             "-o", "dump.log", "-v4") + " 2>&1")
    return parse_page_stats(report)


def show_page_stats(label: str, stats: PageStats, parent: str | None) -> None:
    print(f"  {label}: scanned {stats.scanned}, skipped from parent {stats.skipped_parent}, "
          f"written {stats.written} pages, parent={parent or 'none'}")


def push_round(src: KataNode, dst: KataNode, config: Config, round_dir: str) -> None:
    images = f"{config.imgdir}/{round_dir}"
    dst.run("mkdir", "-p", images)
    src.push_dir(images, dst)


def verify_chain(src: KataNode, dst: KataNode, config: Config, round_dirs: list[str]) -> None:
    for round_dir in round_dirs:
        images = f"{config.imgdir}/{round_dir}"
        local, copied = lab.pages_bytes(src, images), lab.pages_bytes(dst, images)
        if local != copied:
            raise AssertionError(f"{round_dir}: {src.name} {local} bytes vs {dst.name} {copied} bytes")
    parents = dst.shell(f"cd {config.imgdir} && for d in */; do "
                        "printf '%s -> %s\\n' \"${d%/}\" \"$(readlink \"$d/parent\")\"; done")
    print("  " + parents.strip().replace("\n", "\n  "))


def migrate(config: Config, src: KataNode, dst: KataNode) -> None:
    act(f"1. Start mpc on {src.name}")
    pid = lab.start_workload(src, config)
    print(f"mpc pid={pid}")
    lab.show_status(lab.request_status(src, pid, config))

    act(f"2. Write {config.rounds} pre-dumps on {src.name} and copy each to {dst.name}")
    parent: str | None = None
    round_dirs: list[str] = []
    precopy_start = now_ms()
    for index in range(1, config.rounds + 1):
        round_dir = str(index)
        stats = dump_round(src, config, pid, "pre-dump", round_dir, parent)
        push_round(src, dst, config, round_dir)
        generations = lab.request_status(src, pid, config).generations
        show_page_stats(f"pre-dump {index}", stats, parent)
        print(f"    Copied to {dst.name}, workload running: generation {generations}")
        parent = round_dir
        round_dirs.append(round_dir)
        time.sleep(1)
    precopy_ms = now_ms() - precopy_start

    before = lab.request_status(src, pid, config)
    act("3. Final dump (downtime starts)")
    frozen = now_ms()
    final_stats = dump_round(src, config, pid, "dump", "final", parent)
    dumped = now_ms()
    round_dirs.append("final")
    alive = src.shell(f"kill -0 {pid} && echo alive", check=False).strip() == "alive"
    show_page_stats("final dump", final_stats, parent)
    print("  source process " + ("still present (stopped)" if alive else "gone"))

    act(f"4. Copy only the final directory: {src.name} -> {dst.name}")
    push_round(src, dst, config, "final")
    copied = now_ms()
    verify_chain(src, dst, config, round_dirs)

    act(f"5. Restore on {dst.name} (downtime ends)")
    restored_pid = lab.restore(dst, config)
    restored = now_ms()
    src.run("kill", "-9", pid)
    print(f"restore OK, pid={restored_pid} (expected {pid})")

    act("6. Verify continuity")
    after = lab.request_status(dst, restored_pid, config)
    lab.show_status(after)
    downtime = Downtime(dumped - frozen, copied - dumped, restored - copied)
    print(f"Pre-copy: {precopy_ms} ms (workload running)")
    print(f"Downtime: final dump {downtime.dump_ms} ms + final directory copy {downtime.copy_ms} ms"
          f" + restore {downtime.restore_ms} ms = {downtime.total_ms} ms")
    lab.verify(before, after, pid, restored_pid)
    print("PASS")


def main() -> int:
    config = parse_config()
    try:
        with lab.kata_lab(replace(config, dst_addr="unused")) as (lab_config, src, dst):
            migrate(lab_config, src, dst)
    except (RuntimeError, AssertionError, TimeoutError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
