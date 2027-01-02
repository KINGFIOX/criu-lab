import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ckptd.daemon import PeriodicCheckpointer
from ckptd.migrate import migrate_checkpoint_assisted
from ckptd.policy import RetentionPolicy
from ckptd.store import CheckpointStore


class FakeTool:
    def __init__(self):
        self.calls = []

    def checkpoint(self, action, pid, images_dir, parent=None, extra=()):
        images_dir.mkdir(parents=True)
        if parent is not None:
            os.symlink(os.path.relpath(parent, images_dir), images_dir / "parent")
        (images_dir / "pages-1.img").write_bytes(b"x")
        self.calls.append((action, pid, parent.name if parent else None, tuple(extra)))

    def dump_stats(self, images_dir):
        return {"frozen_time": 1, "pages_written": 1}

    def merge(self, images_dir, output_dir):
        shutil.copytree(images_dir, output_dir, symlinks=True,
                        ignore=shutil.ignore_patterns("parent", "ckptd.json"))


class FailingTool(FakeTool):
    def checkpoint(self, action, pid, images_dir, parent=None, extra=()):
        images_dir.mkdir(parents=True)
        raise subprocess.CalledProcessError(1, "criu")


class FakeReplica:
    def __init__(self):
        self.calls = []

    def replace_dir(self, local_dir, remote_dir):
        self.calls.append(("replace", Path(local_dir).name, remote_dir))

    def run(self, *args, capture=False):
        self.calls.append(tuple(str(a) for a in args))


class LocalCopy:
    """Exercise the remote filesystem steps in a temporary directory."""

    def push(self, source, target):
        shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True)

    def run(self, *args):
        return subprocess.run(args, check=True, capture_output=True, text=True)


class DaemonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CheckpointStore(Path(self.tmp.name) / "store")
        self.tool = FakeTool()

    def tearDown(self):
        self.tmp.cleanup()

    def checkpointer(self, keep_last=10, max_chain_depth=10, pid=100, tool=None, replica=None):
        return PeriodicCheckpointer(store=self.store, tool=tool or self.tool,
                                    policy=RetentionPolicy(keep_last, max_chain_depth),
                                    pid=pid, interval=0, sleep=lambda _: None,
                                    replica=replica, replica_root="/remote/store")

    def test_snapshots_chain_and_leave_task_running(self):
        checkpointer = self.checkpointer()
        checkpointer.checkpoint_once()
        second = checkpointer.checkpoint_once()
        self.assertEqual(second.parent, 1)
        self.assertEqual(self.tool.calls[1], ("dump", 100, "000001", ("-R",)))

    def test_deep_chain_is_merged_and_old_checkpoints_pruned(self):
        checkpointer = self.checkpointer(keep_last=1, max_chain_depth=2)
        for _ in range(3):
            latest = checkpointer.checkpoint_once()
        self.assertEqual(latest.kind, "merged")
        self.assertEqual([c.seq for c in self.store.checkpoints()], [3])
        self.assertTrue(self.store.is_restorable(3))

    def test_new_pid_starts_a_new_chain(self):
        self.checkpointer(pid=100).checkpoint_once()
        restarted = self.checkpointer(pid=200).checkpoint_once()
        self.assertIsNone(restarted.parent)

    def test_checkpoint_migration_leaves_a_reusable_destination(self):
        self.checkpointer().checkpoint_once()
        dest = CheckpointStore(Path(self.tmp.name) / "destination")
        with patch("ckptd.migrate.remote_restore", return_value=100):
            migrate_checkpoint_assisted(self.store, self.tool, LocalCopy(), 100, str(dest.root))

        self.assertTrue(dest.is_restorable(2))
        self.assertEqual(dest.latest(), self.store.latest())
        resumed = self.checkpointer()
        resumed.store = dest
        self.assertEqual(resumed.checkpoint_once().parent, 2)
        resumed.pid = 200
        self.assertIsNone(resumed.checkpoint_once().parent)

    def test_unavailable_dump_statistics_do_not_prevent_handoff(self):
        self.checkpointer().checkpoint_once()
        dest = CheckpointStore(Path(self.tmp.name) / "destination")
        with patch.object(self.tool, "dump_stats", side_effect=KeyError("dump")), \
                patch("ckptd.migrate.remote_restore", return_value=100) as restore, \
                self.assertLogs("ckptd.migrate", level="WARNING"):
            migrate_checkpoint_assisted(self.store, self.tool, LocalCopy(), 100, str(dest.root))
        restore.assert_called_once()
        self.assertEqual(dest.latest().stats, {})
        self.assertTrue(dest.is_restorable(2))

    def test_interrupted_transfer_never_exposes_partial_final_checkpoint(self):
        class InterruptedCopy(LocalCopy):
            def push(self, source, target):
                if source.name.endswith(".partial"):
                    shutil.copy(source / "ckptd.json", target)
                    raise OSError("interrupted")
                super().push(source, target)

        self.checkpointer().checkpoint_once()
        dest = CheckpointStore(Path(self.tmp.name) / "destination")
        with patch("ckptd.migrate.remote_restore") as restore, self.assertRaises(OSError):
            migrate_checkpoint_assisted(self.store, self.tool, InterruptedCopy(), 100, str(dest.root))
        restore.assert_not_called()
        self.assertEqual(self.store.latest().seq, 1)
        self.assertEqual(dest.latest().seq, 1)
        self.assertFalse(dest.path(2).exists())

    def test_destination_collision_stops_before_final_dump(self):
        self.checkpointer().checkpoint_once()
        dest = CheckpointStore(Path(self.tmp.name) / "destination")
        dest.path(2).mkdir()
        with self.assertRaises(subprocess.CalledProcessError):
            migrate_checkpoint_assisted(self.store, self.tool, LocalCopy(), 100, str(dest.root))
        self.assertEqual(len(self.tool.calls), 1)
        self.assertFalse(dest.path(1).exists())

    def test_dangling_destination_stops_before_copy_or_final_dump(self):
        self.checkpointer().checkpoint_once()
        dest = CheckpointStore(Path(self.tmp.name) / "destination")
        dest.path(2).symlink_to("missing")
        with self.assertRaises(subprocess.CalledProcessError):
            migrate_checkpoint_assisted(self.store, self.tool, LocalCopy(), 100, str(dest.root))
        self.assertEqual(len(self.tool.calls), 1)
        self.assertFalse(dest.path(1).exists())
        self.assertEqual(os.readlink(dest.path(2)), "missing")

    def test_interrupted_ancestor_is_hidden_and_source_keeps_running(self):
        class InterruptedCopy(LocalCopy):
            def push(self, source, target):
                if source.name == "000002":
                    Path(target).mkdir(exist_ok=True)
                    shutil.copy(source / "ckptd.json", target)
                    shutil.copy(source / "parent", target, follow_symlinks=False)
                    raise OSError("interrupted")
                super().push(source, target)

        for _ in range(2):
            self.checkpointer().checkpoint_once()
        dest = CheckpointStore(Path(self.tmp.name) / "destination")
        with patch("ckptd.migrate.remote_restore") as restore, self.assertRaisesRegex(OSError, "interrupted"):
            migrate_checkpoint_assisted(self.store, self.tool, InterruptedCopy(), 100, str(dest.root))
        restore.assert_not_called()
        self.assertEqual(len(self.tool.calls), 2)
        self.assertEqual(dest.sequences(), [1])
        self.assertTrue(dest.is_restorable(1))
        self.assertFalse(dest.is_restorable(2))
        self.assertFalse(dest.path(2).exists())
        self.assertTrue((dest.staging(2) / "ckptd.json").is_file())

    def test_existing_ancestor_and_staging_are_never_overwritten(self):
        self.checkpointer().checkpoint_once()
        for name in ("000001", ".000001.partial"):
            with self.subTest(name=name):
                dest = CheckpointStore(Path(self.tmp.name) / "destination" / name)
                existing = dest.root / name
                existing.mkdir()
                image = existing / "pages-1.img"
                image.write_bytes(b"original")
                with self.assertRaises(subprocess.CalledProcessError):
                    migrate_checkpoint_assisted(self.store, self.tool, LocalCopy(), 100, str(dest.root))
                self.assertEqual(len(self.tool.calls), 1)
                self.assertEqual(image.read_bytes(), b"original")

    def test_previous_partial_transfer_is_not_reused(self):
        self.checkpointer().checkpoint_once()
        dest = CheckpointStore(Path(self.tmp.name) / "destination")
        dest.staging(2).mkdir()
        old_image = dest.staging(2) / "pages-1.img"
        old_image.write_bytes(b"old")
        with self.assertRaises(subprocess.CalledProcessError):
            migrate_checkpoint_assisted(self.store, self.tool, LocalCopy(), 100, str(dest.root))
        self.assertEqual(len(self.tool.calls), 1)
        self.assertEqual(old_image.read_bytes(), b"old")
        self.assertFalse(dest.path(2).exists())

    def test_failed_restore_keeps_complete_copy_for_retry(self):
        self.checkpointer().checkpoint_once()
        dest = CheckpointStore(Path(self.tmp.name) / "destination")
        with patch("ckptd.migrate.remote_restore", side_effect=RuntimeError("restore failed")), \
                self.assertRaises(RuntimeError):
            migrate_checkpoint_assisted(self.store, self.tool, LocalCopy(), 100, str(dest.root))
        self.assertEqual(self.store.latest().seq, 1)
        self.assertTrue(self.store.staging(2).exists())
        self.assertTrue(dest.is_restorable(2))

    def test_failed_dump_leaves_nothing_behind(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.checkpointer(tool=FailingTool()).checkpoint_once()
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_replica_receives_new_checkpoint_and_drops_pruned(self):
        replica = FakeReplica()
        checkpointer = self.checkpointer(keep_last=1, max_chain_depth=1, replica=replica)
        checkpointer.checkpoint_once()
        checkpointer.checkpoint_once()
        self.assertIn(("replace", "000002", "/remote/store/000002"), replica.calls)
        self.assertIn(("rm", "-rf", "/remote/store/000001"), replica.calls)

    def test_run_stops_when_rounds_are_done(self):
        self.assertEqual(self.checkpointer().run(rounds=2), 2)


if __name__ == "__main__":
    unittest.main()
