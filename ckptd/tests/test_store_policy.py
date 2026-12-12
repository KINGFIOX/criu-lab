import os
import tempfile
import unittest
from pathlib import Path

from ckptd.policy import RetentionPolicy, select_checkpoint
from ckptd.store import Checkpoint, CheckpointStore


def add_checkpoint(store, seq, parent=None, created=None, pid=100):
    staging = store.staging(seq)
    staging.mkdir()
    if parent is not None:
        os.symlink(os.path.relpath(store.path(parent), staging), staging / "parent")
    store.commit(Checkpoint(seq=seq, kind="snapshot", parent=parent,
                            created=created if created is not None else float(seq), pid=pid))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CheckpointStore(Path(self.tmp.name) / "store")

    def tearDown(self):
        self.tmp.cleanup()

    def test_commit_publishes_checkpoint(self):
        add_checkpoint(self.store, 1)
        self.assertEqual([c.seq for c in self.store.checkpoints()], [1])
        self.assertFalse(self.store.staging(1).exists())

    def test_next_seq_counts_staging_directories(self):
        add_checkpoint(self.store, 1)
        self.store.staging(2).mkdir()
        self.assertEqual(self.store.next_seq(), 3)

    def test_chain_walks_parents(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        add_checkpoint(self.store, 3, parent=2)
        self.assertEqual(self.store.chain(3), [3, 2, 1])

    def test_broken_parent_makes_checkpoint_unrestorable(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        (self.store.path(1) / "ckptd.json").unlink()
        self.assertFalse(self.store.is_restorable(2))

    def test_remove_refuses_parent_of_another_checkpoint(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        with self.assertRaises(ValueError):
            self.store.remove(1)

    def test_replace_with_merged_cuts_parent(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        merged = self.store.root / ".000002.merged"
        merged.mkdir()
        self.store.replace_with_merged(2, merged)
        self.assertEqual(self.store.get(2).parent, None)
        self.assertEqual(self.store.get(2).kind, "merged")
        self.assertTrue(self.store.is_restorable(2))


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CheckpointStore(Path(self.tmp.name) / "store")

    def tearDown(self):
        self.tmp.cleanup()

    def test_retention_keeps_ancestors_of_kept_checkpoints(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        add_checkpoint(self.store, 3, parent=2)
        self.assertEqual(RetentionPolicy(keep_last=1, max_chain_depth=10).doomed(self.store), [])

    def test_retention_drops_checkpoints_outside_kept_chains_newest_first(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        add_checkpoint(self.store, 3)
        self.assertEqual(RetentionPolicy(keep_last=1, max_chain_depth=10).doomed(self.store), [2, 1])

    def test_merge_needed_when_chain_is_too_deep(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        policy = RetentionPolicy(keep_last=5, max_chain_depth=1)
        self.assertTrue(policy.needs_merge(self.store, 2))
        self.assertFalse(policy.needs_merge(self.store, 1))

    def test_select_latest_before_timestamp(self):
        add_checkpoint(self.store, 1, created=10.0)
        add_checkpoint(self.store, 2, created=20.0)
        add_checkpoint(self.store, 3, created=30.0)
        self.assertEqual(select_checkpoint(self.store, before=25.0).seq, 2)

    def test_select_skips_unrestorable(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2)
        add_checkpoint(self.store, 3, parent=2)
        (self.store.path(2) / "ckptd.json").unlink()
        self.assertEqual(select_checkpoint(self.store).seq, 1)

    def test_select_by_sequence(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2)
        self.assertEqual(select_checkpoint(self.store, seq=1).seq, 1)
        with self.assertRaises(LookupError):
            select_checkpoint(self.store, seq=9)


if __name__ == "__main__":
    unittest.main()
