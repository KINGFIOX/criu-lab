import json
import os
import shutil
import stat
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

METADATA_NAME = "ckptd.json"


@dataclass(frozen=True)
class Checkpoint:
    seq: int
    kind: str
    parent: Optional[int]
    created: float
    pid: int
    stats: dict = field(default_factory=dict)


def tree_bytes(path):
    return sum(item.stat().st_size for item in Path(path).rglob("*")
               if item.is_file() and not item.is_symlink())


class CheckpointStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, seq):
        return self.root / f"{seq:06d}"

    def staging(self, seq):
        return self.root / f".{seq:06d}.partial"

    def get(self, seq):
        path = self.path(seq) / METADATA_NAME
        try:
            if not stat.S_ISDIR(path.parent.lstat().st_mode):
                raise ValueError("expected a checkpoint directory")
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError("expected a regular metadata file")
            text = path.read_text(encoding="utf-8")
            checkpoint = Checkpoint(**json.loads(text))
            if type(checkpoint.seq) is not int or checkpoint.seq != seq:
                raise ValueError("sequence does not match directory")
            parent = checkpoint.parent
            if parent is not None and (type(parent) is not int or not 0 < parent < seq):
                raise ValueError("invalid parent sequence")
            if not isinstance(checkpoint.kind, str) or type(checkpoint.pid) is not int:
                raise ValueError("invalid kind or pid")
            if not isinstance(checkpoint.stats, dict):
                raise ValueError("invalid stats")
            if type(checkpoint.created) not in (float, int):
                raise ValueError("invalid creation time")
            # list must be able to render the stored timestamp.
            datetime.fromtimestamp(checkpoint.created)
        except FileNotFoundError:
            raise
        except (TypeError, ValueError, OverflowError, OSError, RecursionError) as exc:
            raise ValueError(f"{path}: {exc}") from exc
        self._check_parent(checkpoint)
        return checkpoint

    def _check_parent(self, checkpoint):
        link = self.path(checkpoint.seq) / "parent"
        try:
            if checkpoint.parent is None:
                try:
                    link.lstat()
                except FileNotFoundError:
                    return
                raise ValueError(f"{link}: unexpected parent")
            target = self.path(checkpoint.parent)
            # Resolving to the right inode today is insufficient. A detour
            # through another snapshot breaks when retention removes it.
            expected = f"../{target.name}"
            if os.readlink(link) != expected or not stat.S_ISDIR(target.lstat().st_mode):
                raise ValueError(f"{link}: expected a direct link to {expected}")
        except OSError as exc:
            raise ValueError(f"{link}: {exc}") from exc

    def sequences(self):
        # Include occupied slots even if a directory was replaced by a file.
        return sorted(int(entry.name) for entry in self.root.iterdir()
                      if entry.name.isdecimal() and entry == self.path(int(entry.name)))

    def checkpoints(self):
        # Retention and deletion require a complete view of dependencies.
        return [self.get(seq) for seq in self.sequences()]

    def latest(self):
        found = self.checkpoints()
        return found[-1] if found else None

    def next_seq(self):
        # Six digits is a minimum width. Include .<seq>.partial and merge work.
        stems = (entry.name.lstrip(".").partition(".")[0] for entry in self.root.iterdir())
        return 1 + max((int(s) for s in stems if len(s) >= 6 and s.isdecimal()), default=0)

    def write_metadata(self, checkpoint):
        staging = self.staging(checkpoint.seq)
        (staging / METADATA_NAME).write_text(json.dumps(asdict(checkpoint)))

    def publish(self, seq):
        self.staging(seq).rename(self.path(seq))

    def commit(self, checkpoint):
        self.write_metadata(checkpoint)
        self.publish(checkpoint.seq)

    def discard_staging(self, seq):
        shutil.rmtree(self.staging(seq), ignore_errors=True)

    def chain(self, seq):
        seqs = []
        current = seq
        while current is not None:
            if current in seqs:
                raise ValueError(f"checkpoint chain loops at {current}")
            seqs.append(current)
            current = self.get(current).parent
        return seqs

    def is_restorable(self, seq):
        try:
            self.chain(seq)
        except (FileNotFoundError, ValueError):
            return False
        return True

    def replace_with_merged(self, seq, merged_dir):
        original = self.get(seq)
        merged = Checkpoint(seq=seq, kind="merged", parent=None, created=original.created,
                            pid=original.pid, stats=original.stats)
        (merged_dir / METADATA_NAME).write_text(json.dumps(asdict(merged)))
        retired = self.root / f".{seq:06d}.retired"
        self.path(seq).rename(retired)
        merged_dir.rename(self.path(seq))
        shutil.rmtree(retired)
        return merged

    def remove(self, seq):
        dependents = [c.seq for c in self.checkpoints() if c.parent == seq]
        if dependents:
            raise ValueError(f"checkpoint {seq} is the parent of {dependents}")
        shutil.rmtree(self.path(seq))
