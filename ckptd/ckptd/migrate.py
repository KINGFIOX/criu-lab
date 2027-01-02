import logging
import os
import subprocess
import time
from pathlib import Path

from .criu import CriuTool
from .remote import RemoteNode
from .store import Checkpoint, CheckpointStore, tree_bytes
from .workload import generations_continue, remote_status, request_status


def since(start):
    return round(time.monotonic() - start, 3)


def remote_restore(remote, tool, remote_dir, extra=()):
    remote.run(tool.criu, "restore", "-D", remote_dir, "-d", "-o", "restore.log",
               f"-v{tool.log_level}", "--pidfile", "restore.pid", *extra)
    return int(remote.run("cat", f"{remote_dir}/restore.pid", capture=True).stdout)


def migrate_cold(tool, remote, pid, local_dir, remote_dir):
    start = time.monotonic()
    tool.checkpoint("dump", pid, local_dir)
    dumped = since(start)
    remote.push(local_dir, remote_dir)
    pushed = since(start)
    new_pid = remote_restore(remote, tool, remote_dir)
    return {"mode": "cold", "dump_s": dumped, "push_s": round(pushed - dumped, 3),
            "downtime_s": since(start), "downtime_bytes": tree_bytes(local_dir), "pid": new_pid}


def migrate_precopy(tool, remote, pid, local_root, remote_root, dest_address, port, rounds):
    start = time.monotonic()
    for index in range(1, rounds + 1):
        final = index == rounds
        local_dir = local_root / str(index)
        remote_dir = f"{remote_root}/{index}"
        remote.run("mkdir", "-p", remote_dir)
        parent_args = ()
        if index > 1:
            remote.run("ln", "-sfn", f"../{index - 1}", f"{remote_dir}/parent")
            parent_args = ("--prev-images-dir", f"../{index - 1}")
        remote.run(tool.criu, "page-server", "-D", remote_dir, "--port", port, "-d",
                   "-o", "page-server.log", f"-v{tool.log_level}")
        if final:
            downtime_start = time.monotonic()
        local_dir.mkdir(parents=True)
        tool.run("dump" if final else "pre-dump", "-t", pid, "-D", local_dir, "--page-server",
                 "--address", dest_address, "--port", port, "--track-mem", "-o", "dump.log",
                 f"-v{tool.log_level}", *parent_args)
    remote.push(local_dir, remote_dir)
    new_pid = remote_restore(remote, tool, remote_dir)
    return {"mode": "precopy", "rounds": rounds, "precopy_s": round(downtime_start - start, 3),
            "downtime_s": since(downtime_start), "total_s": since(start),
            "downtime_bytes": tree_bytes(local_dir), "pid": new_pid}


def migrate_lazy(tool, remote, pid, local_dir, remote_dir, source_address, port):
    start = time.monotonic()
    local_dir.mkdir(parents=True)
    ready_read, ready_write = os.pipe()
    dumper = subprocess.Popen([tool.criu, "dump", "-t", str(pid), "-D", str(local_dir), "--lazy-pages",
                               "--port", str(port), "--status-fd", str(ready_write), "-o", "dump.log",
                               f"-v{tool.log_level}"], pass_fds=(ready_write,))
    os.close(ready_write)
    ready = os.read(ready_read, 1)
    os.close(ready_read)
    if ready != b"\0":
        dumper.kill()
        raise RuntimeError("lazy dump did not start serving pages")
    remote.push(local_dir, remote_dir)
    remote.run(tool.criu, "lazy-pages", "--page-server", "--address", source_address, "--port", port,
               "-D", remote_dir, "-d", "-o", "lazy-pages.log", f"-v{tool.log_level}")
    new_pid = remote_restore(remote, tool, remote_dir, extra=("--lazy-pages",))
    downtime = since(start)
    if dumper.wait():
        raise subprocess.CalledProcessError(dumper.returncode, "criu dump --lazy-pages")
    return {"mode": "lazy", "downtime_s": downtime, "total_s": since(start),
            "downtime_bytes": tree_bytes(local_dir), "pid": new_pid}


def _prepare_checkpoint_transfer(remote, remote_root, sequences):
    slots = {n: (f"{remote_root}/.{n:06d}.partial", f"{remote_root}/{n:06d}")
             for n in sequences}
    # Check all names in one SSH call before copying anything. -e alone
    # misses dangling symlinks, which would cause mv to fail after dump.
    remote.run("sh", "-c", """
        for path in "$@"; do
            if [ -e "$path" ] || [ -L "$path" ]; then
                echo "checkpoint destination already exists: $path" >&2
                exit 1
            fi
        done
    """, "sh", *(path for pair in slots.values() for path in pair))
    remote.run("mkdir", "-p", "--", remote_root)
    return slots


def _publish_checkpoint(remote, source, stage, destination):
    remote.push(source, stage)
    remote.run("mv", "-T", "--", stage, destination)


def migrate_checkpoint_assisted(store, tool, remote, pid, remote_root):
    latest = store.latest()
    if latest is None or latest.pid != pid:
        raise LookupError(f"no checkpoint chain belongs to pid {pid}")
    start = time.monotonic()
    seq = store.next_seq()
    ancestors = store.chain(latest.seq)
    slots = _prepare_checkpoint_transfer(remote, remote_root, [*ancestors, seq])
    for ancestor in reversed(ancestors):
        stage, destination = slots[ancestor]
        remote.run("mkdir", "--", stage)
        _publish_checkpoint(remote, store.path(ancestor), stage, destination)
    # Reserve the final staging directory before stopping the source.
    remote_stage, destination = slots[seq]
    remote.run("mkdir", "--", remote_stage)
    replicated = since(start)
    downtime_start = time.monotonic()
    staging = store.staging(seq)
    tool.checkpoint("dump", pid, staging, parent=store.path(latest.seq))
    # The destination reuses this directory as a checkpoint store. Include the
    # final record in the transfer, but publish locally only after restore.
    created = time.time()
    try:
        stats = tool.dump_stats(staging)
        if not isinstance(stats, dict):
            raise ValueError("invalid dump stats")
    except (OSError, subprocess.CalledProcessError, LookupError, TypeError, ValueError) as exc:
        # The source has already stopped. Statistics are optional for restore.
        logging.getLogger(__name__).warning("Missing final dump statistics: %s", exc)
        stats = {}
    final = Checkpoint(seq=seq, kind="final", parent=latest.seq, created=created, pid=pid, stats=stats)
    store.write_metadata(final)
    _publish_checkpoint(remote, staging, remote_stage, destination)
    new_pid = remote_restore(remote, tool, destination)
    downtime = since(downtime_start)
    downtime_bytes = tree_bytes(staging)
    store.publish(seq)
    return {"mode": "checkpoint", "replicate_s": replicated, "downtime_s": downtime,
            "downtime_bytes": downtime_bytes, "pid": new_pid}


def run_migration(args):
    tool = CriuTool(args.criu_src, args.log_level)
    remote = RemoteNode(args.to)
    before = request_status(args.pid, args.status)
    label = f"{args.mode}-{int(time.time())}"
    local_dir = Path(args.workdir) / label
    remote_dir = f"{args.remote_workdir}/{label}"
    if args.mode == "cold":
        record = migrate_cold(tool, remote, args.pid, local_dir, remote_dir)
    elif args.mode == "precopy":
        record = migrate_precopy(tool, remote, args.pid, local_dir, remote_dir,
                                 args.dest_address, args.port, args.rounds)
    elif args.mode == "lazy":
        record = migrate_lazy(tool, remote, args.pid, local_dir, remote_dir,
                              args.source_address, args.port)
    else:
        record = migrate_checkpoint_assisted(CheckpointStore(args.root), tool, remote,
                                             args.pid, args.remote_root)
    after = remote_status(remote, record["pid"], args.status)
    record.update(verdict=after["verdict"], continuity=generations_continue(before, after),
                  workers=len(after["generations"]))
    return record
