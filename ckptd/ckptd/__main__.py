import argparse
import datetime
import json
import sys
from pathlib import Path

from .criu import CriuTool
from .daemon import PeriodicCheckpointer, compact, process_alive
from .policy import RetentionPolicy, select_checkpoint
from .remote import RemoteNode
from .store import CheckpointStore


def iso_timestamp(text):
    return datetime.datetime.fromisoformat(text).timestamp()


def run_checkpointer(args):
    checkpointer = PeriodicCheckpointer(
        store=CheckpointStore(args.root), tool=CriuTool(args.criu_src, args.log_level),
        policy=RetentionPolicy(args.keep_last, args.max_depth), pid=args.pid,
        interval=args.interval, alive=process_alive,
        replica=RemoteNode(args.replicate_to) if args.replicate_to else None,
        replica_root=args.replica_root or str(args.root))
    checkpointer.run(args.rounds)
    return 0


def list_checkpoints(args):
    store = CheckpointStore(args.root)
    for seq in store.sequences():
        try:
            checkpoint = store.get(seq)
        except (FileNotFoundError, ValueError) as exc:
            print(f"{seq:06d} invalid  restorable=False error={exc}")
            continue
        created = datetime.datetime.fromtimestamp(checkpoint.created).isoformat(timespec="seconds")
        print(f"{checkpoint.seq:06d} {checkpoint.kind:8} parent={checkpoint.parent} created={created} "
              f"frozen_us={checkpoint.stats.get('frozen_time')} "
              f"pages_written={checkpoint.stats.get('pages_written')} "
              f"restorable={store.is_restorable(checkpoint.seq)}")
    return 0


def restore_checkpoint(args):
    store = CheckpointStore(args.root)
    try:
        checkpoint = select_checkpoint(store, seq=args.seq, before=args.before)
    except LookupError as exc:
        print(f"restore: {exc}", file=sys.stderr)
        return 1
    pid = CriuTool(args.criu_src, args.log_level).restore(store.path(checkpoint.seq))
    print(f"restored checkpoint {checkpoint.seq:06d} as pid {pid}")
    return 0


def merge_checkpoint(args):
    store = CheckpointStore(args.root)
    try:
        store.chain(args.seq)
    except (FileNotFoundError, ValueError) as exc:
        print(f"merge: {exc}", file=sys.stderr)
        return 1
    merged = compact(store, CriuTool(args.criu_src, args.log_level), args.seq)
    print(f"checkpoint {merged.seq:06d} is now standalone")
    return 0


def migrate_process(args):
    from .migrate import run_migration
    record = run_migration(args)
    with open(args.results, "a") as results:
        results.write(json.dumps(record) + "\n")
    print(json.dumps(record))
    return 0 if record["verdict"] == "PASS" and record["continuity"] else 1


def bench_mechanisms(args):
    from .bench import run_bench
    return run_bench(args)


def add_common(parser):
    parser.add_argument("--criu-src", type=Path, default=Path("/opt/criu"))
    parser.add_argument("--log-level", type=int, default=4)


def build_parser():
    parser = argparse.ArgumentParser(prog="ckptd")
    commands = parser.add_subparsers(required=True)

    run = commands.add_parser("run", help="checkpoint a process tree periodically")
    add_common(run)
    run.add_argument("--root", type=Path, required=True)
    run.add_argument("--pid", type=int, required=True)
    run.add_argument("--interval", type=float, default=10.0)
    run.add_argument("--keep-last", type=int, default=3)
    run.add_argument("--max-depth", type=int, default=4)
    run.add_argument("--rounds", type=int)
    run.add_argument("--replicate-to")
    run.add_argument("--replica-root")
    run.set_defaults(func=run_checkpointer)

    listing = commands.add_parser("list", help="list checkpoints")
    listing.add_argument("--root", type=Path, required=True)
    listing.set_defaults(func=list_checkpoints)

    restore = commands.add_parser("restore", help="restore a selected checkpoint")
    add_common(restore)
    restore.add_argument("--root", type=Path, required=True)
    restore.add_argument("--seq", type=int)
    restore.add_argument("--before", type=iso_timestamp)
    restore.set_defaults(func=restore_checkpoint)

    merge = commands.add_parser("merge", help="make a checkpoint standalone")
    add_common(merge)
    merge.add_argument("--root", type=Path, required=True)
    merge.add_argument("--seq", type=int, required=True)
    merge.set_defaults(func=merge_checkpoint)

    migrate = commands.add_parser("migrate", help="move a process tree to another node")
    add_common(migrate)
    migrate.add_argument("--mode", choices=("cold", "precopy", "lazy", "checkpoint"), required=True)
    migrate.add_argument("--pid", type=int, required=True)
    migrate.add_argument("--to", required=True)
    migrate.add_argument("--status", type=Path, default=Path("/var/tmp/mpc.status"))
    migrate.add_argument("--workdir", type=Path, default=Path("/var/lib/ckptd/migrate"))
    migrate.add_argument("--remote-workdir", default="/var/lib/ckptd/migrate")
    migrate.add_argument("--root", type=Path, default=Path("/var/lib/ckptd/mpc"))
    migrate.add_argument("--remote-root", default="/var/lib/ckptd/mpc")
    migrate.add_argument("--dest-address")
    migrate.add_argument("--source-address")
    migrate.add_argument("--port", type=int, default=27000)
    migrate.add_argument("--rounds", type=int, default=3)
    migrate.add_argument("--results", type=Path, default=Path("migrate.jsonl"))
    migrate.set_defaults(func=migrate_process)

    bench = commands.add_parser("bench", help="compare CRIU state saving mechanisms")
    from .bench import MECHANISMS
    add_common(bench)
    bench.add_argument("--skip", choices=[m.name for m in MECHANISMS],
                       help="omit one unsupported benchmark mechanism")
    bench.add_argument("--binary", type=Path, required=True)
    bench.add_argument("--workers", type=int, default=4)
    bench.add_argument("--mib", type=int, default=256)
    bench.add_argument("--touches", type=int, default=50)
    bench.add_argument("--pause", type=float, default=2.0)
    bench.add_argument("--repeat", type=int, default=5)
    bench.add_argument("--status", type=Path, default=Path("/var/tmp/ckptd-bench.status"))
    bench.add_argument("--workdir", type=Path, default=Path("/var/lib/ckptd/bench"))
    bench.add_argument("--out", type=Path, required=True)
    bench.set_defaults(func=bench_mechanisms)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
