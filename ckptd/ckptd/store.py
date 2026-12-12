import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

METADATA_NAME = "ckptd.json"


@dataclass(frozen=True)
class Checkpoint:
    seq: int
    kind: str
    parent: int | None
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
        return Checkpoint(**json.loads((self.path(seq) / METADATA_NAME).read_text()))

    def checkpoints(self):
        return [self.get(int(entry.name)) for entry in sorted(self.root.iterdir())
                if entry.name.isdigit() and (entry / METADATA_NAME).is_file()]

    def latest(self):
        found = self.checkpoints()
        return found[-1] if found else None

    def next_seq(self):
        used = [int(entry.name.lstrip(".")[:6]) for entry in self.root.iterdir()
                if entry.name.lstrip(".")[:6].isdigit()]
        return max(used, default=0) + 1

    def commit(self, checkpoint):
        staging = self.staging(checkpoint.seq)
        (staging / METADATA_NAME).write_text(json.dumps(asdict(checkpoint)))
        staging.rename(self.path(checkpoint.seq))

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
            seqs = self.chain(seq)
        except (FileNotFoundError, ValueError):
            return False
        for child, parent in zip(seqs, seqs[1:]):
            link = self.path(child) / "parent"
            if not link.is_symlink() or link.resolve() != self.path(parent).resolve():
                return False
        return not os.path.lexists(self.path(seqs[-1]) / "parent")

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
