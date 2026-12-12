import os
import time
from dataclasses import dataclass, field

from .store import Checkpoint


def process_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def compact(store, tool, seq):
    merged_dir = store.root / f".{seq:06d}.merged"
    tool.merge(store.path(seq), merged_dir)
    return store.replace_with_merged(seq, merged_dir)


@dataclass
class PeriodicCheckpointer:
    store: object
    tool: object
    policy: object
    pid: int
    interval: float
    replica: object = None
    replica_root: str = ""
    clock: object = field(default=time.monotonic)
    sleep: object = field(default=time.sleep)
    alive: object = field(default=lambda pid: True)

    def incremental_parent(self):
        latest = self.store.latest()
        if latest is None or latest.pid != self.pid:
            return None
        return latest

    def dump_snapshot(self, parent):
        seq = self.store.next_seq()
        staging = self.store.staging(seq)
        try:
            self.tool.checkpoint("dump", self.pid, staging,
                                 parent=self.store.path(parent.seq) if parent else None,
                                 extra=("-R",))
            stats = self.tool.dump_stats(staging)
        except BaseException:
            self.store.discard_staging(seq)
            raise
        checkpoint = Checkpoint(seq=seq, kind="snapshot", parent=parent.seq if parent else None,
                                created=time.time(), pid=self.pid, stats=stats)
        self.store.commit(checkpoint)
        return checkpoint

    def replicate(self, checkpoint, doomed):
        if self.replica is None:
            return
        self.replica.replace_dir(self.store.path(checkpoint.seq),
                                 f"{self.replica_root}/{checkpoint.seq:06d}")
        for seq in doomed:
            self.replica.run("rm", "-rf", f"{self.replica_root}/{seq:06d}")

    def checkpoint_once(self):
        checkpoint = self.dump_snapshot(self.incremental_parent())
        if self.policy.needs_merge(self.store, checkpoint.seq):
            checkpoint = compact(self.store, self.tool, checkpoint.seq)
        doomed = self.policy.doomed(self.store)
        for seq in doomed:
            self.store.remove(seq)
        self.replicate(checkpoint, doomed)
        return checkpoint

    def run(self, rounds=None):
        completed = 0
        while (rounds is None or completed < rounds) and self.alive(self.pid):
            started = self.clock()
            checkpoint = self.checkpoint_once()
            completed += 1
            print(f"checkpoint {checkpoint.seq:06d} {checkpoint.kind} parent={checkpoint.parent} "
                  f"frozen_us={checkpoint.stats.get('frozen_time')} "
                  f"pages_written={checkpoint.stats.get('pages_written')}", flush=True)
            self.sleep(max(0.0, self.interval - (self.clock() - started)))
        return completed
