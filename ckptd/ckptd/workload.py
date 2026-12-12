import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class WorkloadSpec:
    binary: Path
    workers: int
    mib_per_worker: int
    touches_per_tick: int
    status_path: Path

    def argv(self):
        return [str(self.binary), str(self.workers), str(self.mib_per_worker),
                str(self.touches_per_tick), str(self.status_path)]


def start_workload(spec):
    return subprocess.Popen(spec.argv(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True, cwd="/")


def parse_status(text):
    verdict = None
    generations = []
    for line in text.splitlines():
        fields = line.split()
        if fields and fields[0] == "worker":
            generations.append(int(dict(zip(fields[0::2], fields[1::2]))["generation"]))
        elif fields and fields[0] == "verdict":
            verdict = fields[1]
    return {"verdict": verdict, "generations": generations}


def request_status(pid, status_path, timeout=10.0):
    status_path = Path(status_path)
    status_path.unlink(missing_ok=True)
    os.kill(pid, signal.SIGUSR1)
    deadline = time.monotonic() + timeout
    while not status_path.exists():
        if time.monotonic() > deadline:
            raise TimeoutError(f"workload {pid} did not publish {status_path}")
        time.sleep(0.05)
    return parse_status(status_path.read_text())


def remote_status(remote, pid, status_path):
    script = ('rm -f "$2"; kill -USR1 "$1"; i=0; '
              'while [ ! -s "$2" ] && [ $i -lt 200 ]; do sleep 0.05; i=$((i+1)); done; cat "$2"')
    return parse_status(remote.run("sh", "-c", script, "sh", pid, status_path, capture=True).stdout)


def stop_workload(pid, timeout=10.0):
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    while Path(f"/proc/{pid}").exists() and time.monotonic() < deadline:
        time.sleep(0.05)


def generations_continue(before, after):
    return len(before["generations"]) == len(after["generations"]) and all(
        later >= earlier for earlier, later in zip(before["generations"], after["generations"]))
