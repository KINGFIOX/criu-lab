import csv
import shutil
import time
from dataclasses import dataclass

from .criu import CriuTool
from .store import tree_bytes
from .workload import WorkloadSpec, generations_continue, request_status, start_workload, stop_workload


@dataclass(frozen=True)
class Mechanism:
    name: str
    rounds: tuple


MECHANISMS = (
    Mechanism("dump", (("dump", ()),)),
    Mechanism("dump-compressed", (("dump", ("-c",)),)),
    Mechanism("predump-splice", (("pre-dump", ()), ("dump", ()))),
    Mechanism("predump-read", (("pre-dump", ("--pre-dump-mode", "read")), ("dump", ()))),
    Mechanism("predump-splice-x3", (("pre-dump", ()),) * 3 + (("dump", ()),)),
    Mechanism("snapshots-x3", (("dump", ("-R",)),) * 3 + (("dump", ()),)),
)

FIELDS = ("mechanism", "repeat", "rounds", "frozen_us", "memdump_us", "memwrite_us",
          "pages_written", "image_bytes", "restore_ms", "verdict", "continuity")


def measure(tool, spec, mechanism, workdir, pause):
    process = start_workload(spec)
    time.sleep(pause)
    before = request_status(process.pid, spec.status_path)
    stats = []
    previous = None
    for index, (action, extra) in enumerate(mechanism.rounds):
        if index:
            time.sleep(pause)
        images_dir = workdir / str(index)
        tool.checkpoint(action, process.pid, images_dir, parent=previous, extra=extra)
        stats.append(tool.dump_stats(images_dir))
        previous = images_dir
    process.wait()
    started = time.monotonic()
    restored = tool.restore(previous)
    restore_ms = round((time.monotonic() - started) * 1000, 1)
    after = request_status(restored, spec.status_path)
    stop_workload(restored)
    final = stats[-1]
    return {
        "rounds": len(stats),
        "frozen_us": final["frozen_time"],
        "memdump_us": final["memdump_time"],
        "memwrite_us": final["memwrite_time"],
        "pages_written": sum(round_stats["pages_written"] for round_stats in stats),
        "image_bytes": tree_bytes(workdir),
        "restore_ms": restore_ms,
        "verdict": after["verdict"],
        "continuity": generations_continue(before, after),
    }


def selected_mechanisms(args):
    return [m for m in MECHANISMS if m.name != args.skip]


def run_bench(args):
    tool = CriuTool(args.criu_src, args.log_level)
    spec = WorkloadSpec(args.binary, args.workers, args.mib, args.touches, args.status)
    failures = 0
    with open(args.out, "w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        for mechanism in selected_mechanisms(args):
            for repeat in range(args.repeat):
                workdir = args.workdir / f"{mechanism.name}-{repeat}"
                shutil.rmtree(workdir, ignore_errors=True)
                row = {"mechanism": mechanism.name, "repeat": repeat,
                       **measure(tool, spec, mechanism, workdir, args.pause)}
                writer.writerow(row)
                output.flush()
                failures += row["verdict"] != "PASS" or not row["continuity"]
                shutil.rmtree(workdir)
    return 1 if failures else 0
