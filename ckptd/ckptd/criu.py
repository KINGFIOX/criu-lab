import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CriuTool:
    source: Path
    log_level: int = 4

    @property
    def criu(self):
        return str(Path(self.source) / "criu" / "criu")

    def run(self, *args):
        subprocess.run([self.criu, *(str(a) for a in args)], check=True)

    def checkpoint(self, action, pid, images_dir, parent=None, extra=()):
        images_dir = Path(images_dir)
        images_dir.mkdir(parents=True, exist_ok=True)
        args = [action, "-t", pid, "-D", images_dir, "-o", "dump.log",
                f"-v{self.log_level}", "--track-mem", *extra]
        if parent is not None:
            args += ["--prev-images-dir", os.path.relpath(parent, images_dir)]
        self.run(*args)

    def restore(self, images_dir, extra=()):
        images_dir = Path(images_dir)
        pidfile = images_dir / "restore.pid"
        pidfile.unlink(missing_ok=True)
        self.run("restore", "-D", images_dir, "-d", "-o", "restore.log",
                 f"-v{self.log_level}", "--pidfile", "restore.pid", *extra)
        return int(pidfile.read_text())

    def crit(self, *args, capture=False):
        env = dict(os.environ, PYTHONPATH=f"{Path(self.source) / 'lib'}:{Path(self.source) / 'crit'}")
        return subprocess.run([sys.executable, "-m", "crit", *(str(a) for a in args)],
                              check=True, env=env, capture_output=capture, text=capture)

    def merge(self, images_dir, output_dir):
        self.crit("merge", images_dir, "-o", output_dir)

    def dump_stats(self, images_dir):
        decoded = self.crit("decode", "-i", Path(images_dir) / "stats-dump", capture=True)
        return json.loads(decoded.stdout)["entries"][0]["dump"]
