import shlex
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class RemoteNode:
    target: str

    def run(self, *args, capture=False):
        command = shlex.join(str(a) for a in args)
        return subprocess.run(["ssh", "-o", "BatchMode=yes", self.target, command],
                              check=True, capture_output=capture, text=True)

    def push(self, local_dir, remote_dir):
        subprocess.run(["rsync", "-a", "--mkpath", f"{local_dir}/", f"{self.target}:{remote_dir}/"],
                       check=True)

    def replace_dir(self, local_dir, remote_dir):
        staging = f"{remote_dir}.partial"
        self.run("rm", "-rf", staging)
        self.push(local_dir, staging)
        self.run("sh", "-c", 'rm -rf "$1" && mv "$2" "$1"', "sh", remote_dir, staging)
