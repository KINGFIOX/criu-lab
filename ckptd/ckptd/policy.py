from dataclasses import dataclass


@dataclass(frozen=True)
class RetentionPolicy:
    keep_last: int
    max_chain_depth: int

    def __post_init__(self):
        if self.keep_last < 1 or self.max_chain_depth < 1:
            raise ValueError("keep_last and max_chain_depth must be at least 1")

    def needs_merge(self, store, seq):
        return len(store.chain(seq)) > self.max_chain_depth

    def doomed(self, store):
        checkpoints = store.checkpoints()
        kept = set()
        for checkpoint in checkpoints[-self.keep_last:]:
            kept.update(store.chain(checkpoint.seq))
        return sorted((c.seq for c in checkpoints if c.seq not in kept), reverse=True)


def select_checkpoint(store, seq=None, before=None):
    candidates = [seq] if seq is not None else reversed(store.sequences())
    for candidate in candidates:
        try:
            checkpoint = store.get(candidate)
            if before is not None and checkpoint.created > before:
                continue
            if checkpoint.parent is not None:
                store.chain(checkpoint.parent)
            return checkpoint
        except (FileNotFoundError, ValueError) as exc:
            if seq is not None:
                raise LookupError(f"cannot read checkpoint {seq:06d}: {exc}") from exc
    if seq is not None:
        raise LookupError(f"checkpoint {seq:06d} is not restorable under the requested constraints")
    raise LookupError("no restorable checkpoint matches the request")
