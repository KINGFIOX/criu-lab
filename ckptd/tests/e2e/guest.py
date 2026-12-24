import ctypes
import errno
import datetime
import os
import subprocess
import sys
import time
from pathlib import Path

from ckptd.store import CheckpointStore
from ckptd.workload import WorkloadSpec, request_status, start_workload, stop_workload

ROOT = Path('/lab/store')
SPEC = WorkloadSpec(Path('/usr/local/bin/mpc'), 2, 8, 12, Path('/lab/status'))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def cli(action, *args):
    command = ['python3', '-m', 'ckptd', action]
    if action != 'list':
        command.extend(['--criu-src', '/lab/tools'])
    if action != 'bench':
        command.extend(['--root', str(ROOT)])
    command.extend(map(str, args))
    print('$', *command, flush=True)
    try:
        subprocess.run(command, check=True, timeout=90)
    except subprocess.SubprocessError:
        for log in Path('/lab').rglob('*.log'):
            for line in log.read_text(errors='replace').splitlines():
                if 'Error' in line:
                    print(log, line)
        raise


def layout(expected):
    cli('list')
    actual = [(c.seq, c.kind, c.parent) for c in STORE.checkpoints()]
    require(actual == expected, actual)
    for seq, _, _ in expected:
        require(STORE.is_restorable(seq), f'Broken chain at {seq}')


def periodic(pid):
    snapshot(pid, rounds=4, keep=2, depth=3)
    layout([(1, 'snapshot', None), (2, 'snapshot', 1), (3, 'snapshot', 2), (4, 'merged', None)])
    snapshot(pid, rounds=1, keep=2, depth=3)
    layout([(4, 'merged', None), (5, 'snapshot', 4)])


def snapshot(pid, rounds, keep=3, depth=4):
    cli('run', '--pid', pid, '--rounds', rounds, '--interval', 0.5,
        '--keep-last', keep, '--max-depth', depth)


def report(pid):
    status = request_status(pid, SPEC.status_path)
    values = status['generations']
    require(status['verdict'] == 'PASS' and len(values) == SPEC.workers, status)
    print(f'pid={pid} generations={values} verdict=PASS')
    return values


def recover(seq, *options):
    checkpoint = STORE.get(seq)
    pidfile = STORE.path(seq) / 'restore.pid'
    pidfile.unlink(missing_ok=True)
    cli('restore', *options)
    pid = int(pidfile.read_text())
    require(pid == checkpoint.pid, f'Unexpected PID {pid}')
    first = report(pid)
    time.sleep(0.25)
    second = report(pid)
    require(all(b > a for a, b in zip(first, second)), 'Worker stalled')
    stop_workload(pid)
    require(not Path(f'/proc/{pid}').exists(), 'Restored PID still present')
    return first


def rollback(pid):
    snapshot(pid, 3)
    layout([(1, 'snapshot', None), (2, 'snapshot', 1), (3, 'snapshot', 2)])
    middle = (STORE.get(2).created + STORE.get(3).created) / 2
    return datetime.datetime.fromtimestamp(middle, datetime.timezone.utc).isoformat()


def transfer(pid):
    snapshot(pid, 3)
    layout([(1, 'snapshot', None), (2, 'snapshot', 1), (3, 'snapshot', 2)])
    cli('merge', '--seq', 3)
    layout([(1, 'snapshot', None), (2, 'snapshot', 1), (3, 'merged', None)])


def bench():
    libc = ctypes.CDLL(None, use_errno=True)
    skip = []
    if libc.process_vm_readv(os.getpid(), None, 0, None, 0, 0) == -1:
        error = ctypes.get_errno()
        if error != errno.ENOSYS:
            raise OSError(error, os.strerror(error))
        print('SKIP predump-read: process_vm_readv unavailable (CONFIG_CROSS_MEMORY_ATTACH)')
        Path('/lab/skipped').write_text('predump-read')
        skip = ['--skip', 'predump-read']
    output = Path('/lab/results.csv')
    cli('bench', '--binary', SPEC.binary, '--workers', SPEC.workers, '--mib', SPEC.mib_per_worker,
        '--touches', SPEC.touches_per_tick, '--pause', 0.5, '--repeat', 1,
        '--workdir', '/lab/bench', '--out', output, *skip)
    print(output.read_text())


def main(action):
    if action == 'bench':
        return bench()
    if action == 'receive':
        layout([(3, 'merged', None)])
        return recover(3)
    Path('/proc/sys/kernel/ns_last_pid').write_text('1000')
    process = start_workload(SPEC)
    try:
        time.sleep(0.5)
        before = report(process.pid)
        cutoff = {'periodic': periodic, 'rollback': rollback, 'transfer': transfer}[action](process.pid)
        report(process.pid)
    finally:
        process.kill()
        process.wait(timeout=5)
    if action == 'transfer':
        return
    if action == 'rollback':
        later = recover(2, '--before', cutoff)
        first = recover(1, '--seq', 1)
        require(all(a < b for a, b in zip(first, later)), 'Rollback did not rewind both workers')
    else:
        first = recover(5)
    require(all(b >= a for a, b in zip(before, first)), 'Progress lost')


if __name__ == '__main__':
    require(Path.cwd() == Path('/lab'), 'Use pytest --e2e on the host')
    STORE = CheckpointStore(ROOT)
    main(sys.argv[1])
