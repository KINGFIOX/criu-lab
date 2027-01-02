import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ckptd.__main__ import main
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

    def test_sequence_numbers_past_six_digits(self):
        add_checkpoint(self.store, 999999)
        add_checkpoint(self.store, 1000000)
        self.assertEqual(select_checkpoint(self.store).seq, 1000000)
        self.assertEqual(self.store.next_seq(), 1000001)
        self.store.staging(1000001).mkdir()
        self.assertEqual(self.store.next_seq(), 1000002)

    def test_looping_parent_link_does_not_block_an_independent_restore(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        link = self.store.path(2) / "parent"
        link.unlink()
        link.symlink_to("parent")
        self.assertFalse(self.store.is_restorable(2))
        self.assertEqual(select_checkpoint(self.store).seq, 1)

    def test_parent_mismatch_blocks_pruning_and_removal(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2)
        add_checkpoint(self.store, 3, parent=2)
        link = self.store.path(3) / "parent"
        link.unlink()
        link.symlink_to("../000001")
        self.assertEqual(select_checkpoint(self.store).seq, 2)
        with self.assertRaises(ValueError):
            RetentionPolicy(1, 3).doomed(self.store)
        with self.assertRaises(ValueError):
            self.store.remove(1)
        self.assertTrue(self.store.path(1).exists())

    def test_unexpected_parent_on_standalone_blocks_removal(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2)
        (self.store.path(2) / "parent").symlink_to("../000001")
        with self.assertRaises(ValueError):
            self.store.remove(1)

    def test_indirect_link_cannot_hide_a_dependency_from_retention(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        add_checkpoint(self.store, 3, parent=1)
        link = self.store.path(3) / "parent"
        for target in ("../000002/parent", "../000002/../000001"):
            with self.subTest(target=target):
                link.unlink()
                link.symlink_to(target)
                self.assertTrue(link.samefile(self.store.path(1)))
                self.assertFalse(self.store.is_restorable(3))
                self.assertEqual(select_checkpoint(self.store).seq, 2)
                with self.assertRaises(ValueError):
                    RetentionPolicy(1, 3).doomed(self.store)
                with self.assertRaises(ValueError):
                    self.store.remove(2)
                self.assertTrue(self.store.path(2).exists())

    def test_unresolvable_parent_with_matching_normalized_path(self):
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2, parent=1)
        link = self.store.path(2) / "parent"
        link.unlink()
        link.symlink_to("../absent/../000001")
        self.assertFalse(self.store.is_restorable(2))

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


class DamagedStoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = CheckpointStore(Path(tmp.name) / "store")
        add_checkpoint(self.store, 1)
        add_checkpoint(self.store, 2)
        add_checkpoint(self.store, 3, parent=2)
        self.meta = self.store.path(2) / "ckptd.json"
        self.meta.write_text('{"seq":')

    def test_latest_and_cutoff_skip_damaged_chain(self):
        self.assertEqual(select_checkpoint(self.store).seq, 1)
        self.assertEqual(select_checkpoint(self.store, before=2.5).seq, 1)
        with self.assertRaises(LookupError):
            select_checkpoint(self.store, before=0.5)

    def test_explicit_restore_never_substitutes_another_checkpoint(self):
        self.assertEqual(select_checkpoint(self.store, seq=1).seq, 1)
        for seq in (2, 3):
            with self.assertRaises(LookupError):
                select_checkpoint(self.store, seq=seq)

    def test_bad_fields_do_not_break_selection(self):
        valid = dict(seq=2, parent=None, pid=100, kind="snapshot", created=2.0)
        for fields in (dict(seq=1), dict(parent="1"), dict(stats=None), dict(created="bad")):
            with self.subTest(fields=fields):
                self.meta.write_text(json.dumps({**valid, **fields}))
                self.assertEqual(select_checkpoint(self.store).seq, 1)

    def assert_damage_is_isolated(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["list", "--root", str(self.store.root)]), 0)
        self.assertRegex(output.getvalue(), r"000001 .*restorable=True")
        self.assertRegex(output.getvalue(), r"000002 .*restorable=False.*ckptd.json")
        self.assertRegex(output.getvalue(), r"000003 .*restorable=False")
        self.assertEqual(select_checkpoint(self.store).seq, 1)
        self.assertEqual(select_checkpoint(self.store, before=2.5).seq, 1)
        self.assertEqual(select_checkpoint(self.store, seq=1).seq, 1)
        with self.assertRaisesRegex(LookupError, "000002"):
            select_checkpoint(self.store, seq=3)
        with self.assertRaises(ValueError):
            self.store.remove(1)

    def test_list_shows_bad_record_and_dependent(self):
        self.assert_damage_is_isolated()

    def test_unreadable_metadata_is_isolated_even_when_running_as_root(self):
        read_text = Path.read_text

        def deny_one(path, *args, **kwargs):
            if path == self.meta:
                raise PermissionError("permission denied")
            return read_text(path, *args, **kwargs)

        with patch.object(Path, "read_text", deny_one):
            self.assert_damage_is_isolated()

    def test_excessive_json_nesting_is_isolated(self):
        self.meta.write_text("[" * 20000 + "]" * 20000)
        self.assert_damage_is_isolated()

    def test_checkpoint_directory_replaced_by_file_is_isolated(self):
        self.meta.unlink()
        self.meta.parent.rmdir()
        self.meta.parent.touch()
        self.assert_damage_is_isolated()

    def test_bad_request_does_not_invoke_criu(self):
        error = io.StringIO()
        with patch("ckptd.__main__.CriuTool.restore") as restore, redirect_stderr(error):
            self.assertEqual(main(["restore", "--root", str(self.store.root), "--seq", "2"]), 1)
            restore.assert_not_called()
        self.assertIn("000002", error.getvalue())

    def test_restore_passes_only_selected_directory_to_criu(self):
        with patch("ckptd.__main__.CriuTool.restore", return_value=100) as restore:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["restore", "--root", str(self.store.root)]), 0)
            restore.assert_called_once_with(self.store.path(1))

    def test_merge_rejects_corrupt_ancestor_before_creating_output(self):
        error = io.StringIO()
        with patch("ckptd.__main__.CriuTool.merge") as merge, redirect_stderr(error):
            self.assertEqual(main(["merge", "--root", str(self.store.root), "--seq", "3"]), 1)
            merge.assert_not_called()
        self.assertIn("000002", error.getvalue())
        self.assertFalse((self.store.root / ".000003.merged").exists())

    def test_retention_and_removal_stay_strict(self):
        with self.assertRaises(ValueError):
            RetentionPolicy(1, 3).doomed(self.store)
        with self.assertRaises(ValueError):
            self.store.remove(1)
        self.assertTrue(self.store.path(1).exists())

    def test_missing_metadata_blocks_removal_but_not_selection(self):
        self.meta.unlink()
        self.assertEqual(select_checkpoint(self.store).seq, 1)
        with self.assertRaises(FileNotFoundError):
            self.store.remove(1)
        self.assertTrue(self.store.path(1).exists())

    def test_no_usable_checkpoint(self):
        (self.store.path(1) / "ckptd.json").write_bytes(b"\xff")
        with self.assertRaises(LookupError):
            select_checkpoint(self.store)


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
