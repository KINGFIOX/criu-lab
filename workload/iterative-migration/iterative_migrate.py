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
    print(f"  {label}: scanned {stats.scanned}，skipped from parent {stats.skipped_parent}，"
          f"written {stats.written} 页，parent={parent or '无'}")


def push_round(src: KataNode, dst: KataNode, config: Config, round_dir: str) -> None:
    images = f"{config.imgdir}/{round_dir}"
    dst.run("mkdir", "-p", images)
    src.push_dir(images, dst)


def verify_chain(src: KataNode, dst: KataNode, config: Config, round_dirs: list[str]) -> None:
    for round_dir in round_dirs:
        images = f"{config.imgdir}/{round_dir}"
        local, copied = lab.pages_bytes(src, images), lab.pages_bytes(dst, images)
        if local != copied:
            raise AssertionError(f"{round_dir}: {src.name} {local} 字节 vs {dst.name} {copied} 字节")
    parents = dst.shell(f"cd {config.imgdir} && for d in */; do "
                        "printf '%s -> %s\\n' \"${d%/}\" \"$(readlink \"$d/parent\")\"; done")
    print("  " + parents.strip().replace("\n", "\n  "))


def migrate(config: Config, src: KataNode, dst: KataNode) -> None:
    act(f"幕1: {src.name} 起 mpc")
    pid = lab.start_workload(src, config)
    print(f"mpc pid={pid}")
    lab.show_status(lab.request_status(src, pid, config))

    act(f"幕2: {config.rounds} 轮 pre-dump 写 {src.name} 本地盘，每轮拷到 {dst.name}（进程不停）")
    parent: str | None = None
    round_dirs: list[str] = []
    precopy_start = now_ms()
    for index in range(1, config.rounds + 1):
        round_dir = str(index)
        stats = dump_round(src, config, pid, "pre-dump", round_dir, parent)
        push_round(src, dst, config, round_dir)
        generations = lab.request_status(src, pid, config).generations
        show_page_stats(f"pre-dump {index}", stats, parent)
        print(f"    已拷到 {dst.name}，仍在跑 generation {generations}")
        parent = round_dir
        round_dirs.append(round_dir)
        time.sleep(1)
    precopy_ms = now_ms() - precopy_start

    before = lab.request_status(src, pid, config)
    act("幕3: final dump（冻结开始）")
    frozen = now_ms()
    final_stats = dump_round(src, config, pid, "dump", "final", parent)
    dumped = now_ms()
    round_dirs.append("final")
    alive = src.shell(f"kill -0 {pid} && echo alive", check=False).strip() == "alive"
    show_page_stats("final dump", final_stats, parent)
    print("  源进程" + ("仍存在(冻结中)" if alive else "已消失"))

    act(f"幕4: 只拷 final 目录 {src.name} → {dst.name}")
    push_round(src, dst, config, "final")
    copied = now_ms()
    verify_chain(src, dst, config, round_dirs)

    act(f"幕5: {dst.name} restore（冻结结束）")
    restored_pid = lab.restore(dst, config)
    restored = now_ms()
    src.run("kill", "-9", pid)
    print(f"restore OK，pid={restored_pid}（应等于 {pid}）")

    act("幕6: 验证")
    after = lab.request_status(dst, restored_pid, config)
    lab.show_status(after)
    downtime = Downtime(dumped - frozen, copied - dumped, restored - copied)
    print(f"预拷贝 {precopy_ms} ms（进程在跑）")
    print(f"停机: final dump {downtime.dump_ms} ms + 拷 final 目录 {downtime.copy_ms} ms"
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
