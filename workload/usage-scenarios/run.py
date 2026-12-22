import argparse
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'live-migration'))
from live_migrate import IMAGE, KATA_RUN_FLAGS, KataNode, ensure_image, quote, run_local

ROOT = '/var/tmp/demo'
IMG = ROOT + '/images'


@contextmanager
def guest():
    cid = run_local(['docker', 'run', '-d', '--network', 'none', *KATA_RUN_FLAGS,
                     IMAGE, 'sleep', 'infinity']).strip()
    try:
        vm = KataNode(cid)
        vm.run('mkdir', '-p', IMG)
        boot = boot_id(vm)
        if boot == Path('/proc/sys/kernel/random/boot_id').read_text().strip():
            raise RuntimeError('host kernel shared')
        print(cid[:12], vm.run('uname', '-r').strip(), boot, flush=True)
        yield vm
    finally:
        run_local(['docker', 'rm', '-f', cid])


def request(vm, command=None):
    send = f'rm -f reply; echo {command} >next; mv next request;' if command else ''
    result = vm.shell(f'set -e; cd {ROOT}; {send} '
                      'timeout 5 sh -c "until test -s reply; do sleep .02; done" '
                      '|| { echo worker-timeout >&2; exit 1; }; cat reply; rm reply')
    print(vm.name[:8], command or 'reply', result.strip(), flush=True)
    pid, token, value = result.split()
    return int(pid), token, int(value)


def start(vm):
    worker = quote('python3', '-c', (HERE / 'worker.py').read_text())
    vm.shell(f'cd {ROOT} && echo 1000 > /proc/sys/kernel/ns_last_pid && '
             f'setsid --fork {worker} </dev/null >/dev/null 2>/dev/null')
    pid, token, value = request(vm)
    if value != 100:
        raise RuntimeError(value)
    return pid, token


def check(vm, pid, token, command, expected):
    actual = request(vm, command)
    if actual != (pid, token, expected):
        raise RuntimeError(actual)


def gone(vm, pid):
    vm.run('timeout', 5, 'sh', '-c', f'while test -d /proc/{pid}; do sleep .02; done')


def dump(vm, pid, *options):
    vm.run('timeout', 20, 'criu', 'dump', '-D', IMG, '-t', pid, *options)
    if '--leave-running' not in options:
        gone(vm, pid)


def restore(vm):
    vm.run('timeout', 20, 'criu', 'restore', '-D', IMG, '-d')


def rollback(vm):
    pid, token = start(vm)
    dump(vm, pid, '--leave-running')
    check(vm, pid, token, 'add', 101)
    vm.run('kill', '-KILL', pid)
    gone(vm, pid)
    restore(vm)
    check(vm, pid, token, 'get', 100)
    check(vm, pid, token, 'add', 101)

def boot_id(vm):
    return vm.run('cat', '/proc/sys/kernel/random/boot_id').strip()


def clone(vm):
    pid, token = start(vm)
    dump(vm, pid)
    with guest() as other:
        if boot_id(vm) == boot_id(other):
            raise RuntimeError('shared kernel')
        vm.push_dir(IMG, other)
        restore(vm)
        restore(other)
        check(vm, pid, token, 'add', 101)
        check(other, pid, token, 'get', 100)
        check(vm, pid, token, 'add', 102)
        check(other, pid, token, 'add', 101)


def reboot():
    with guest() as src:
        before = boot_id(src)
        pid, token = start(src)
        check(src, pid, token, 'add', 101)
        dump(src, pid)
        archive = subprocess.check_output(['docker', 'exec', src.name, 'tar', '-C', IMG, '-cf', '-', '.'])
    print('source removed, checkpoint bytes:', len(archive), flush=True)
    with guest() as dst:
        if boot_id(dst) == before:
            raise RuntimeError('guest did not change')
        subprocess.run(['docker', 'exec', '-i', dst.name, 'tar', '-C', IMG, '-xf', '-'],
                       input=archive, check=True)
        restore(dst)
        check(dst, pid, token, 'get', 101)
        check(dst, pid, token, 'add', 102)


def blocked(vm, pid, reader, writer):
    proc = f'/proc/{pid}'
    for _ in range(20):
        syscall = vm.run('cat', proc + '/syscall').split()
        if syscall[0] == '0' and int(syscall[1], 0) == reader and int(syscall[3], 0) == 1:
            break
    else:
        raise RuntimeError(syscall)
    pipe = vm.run('readlink', f'{proc}/fd/{reader}').strip()
    if not pipe.startswith('pipe:[') or pipe != vm.run('readlink', f'{proc}/fd/{writer}').strip():
        raise RuntimeError(pipe)
    print(f'pid={pid} read({reader}, ..., 1) blocked on {pipe}, writer={writer}')


def hang(vm):
    pid, token = start(vm)
    vm.shell(f'cd {ROOT} && echo hang >next && mv next request')
    vm.run('timeout', 5, 'sh', '-c', f'until test -s {ROOT}/fds; do sleep .02; done')
    reader, writer = map(int, vm.run('cat', ROOT + '/fds').split())
    blocked(vm, pid, reader, writer)
    dump(vm, pid)
    restore(vm)
    blocked(vm, pid, reader, writer)
    vm.shell(f'printf x > /proc/{pid}/fd/{writer}')
    check(vm, pid, token, None, 100)
    check(vm, pid, token, 'add', 101)


def upgrade(vm):
    lib = ROOT + '/math.so'
    vm.run('cp', '/lib64/libm.so.6', lib)
    pid, token = start(vm)
    dump(vm, pid, '--leave-running')
    with guest() as trial:
        vm.push_dir(IMG, trial)
        trial.shell(f'cp /lib64/libm.so.6 {lib} && printf x >> {lib}')
        try:
            restore(trial)
        except RuntimeError as error:
            print('expected rejection:', *(line for line in str(error).splitlines() if 'math.so' in line))
            if 'math.so' not in str(error) or 'size' not in str(error).lower():
                raise
        else:
            raise RuntimeError('modified library accepted')
        trial.run('cp', '/lib64/libm.so.6', lib)
        restore(trial)
        check(trial, pid, token, 'sqrt', 10)
        check(vm, pid, token, 'get', 100)


SCENARIOS = {'rollback': rollback, 'clone': clone, 'reboot': reboot, 'hang': hang, 'upgrade': upgrade}

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('scenario', nargs='?', default='all', choices=['all', *SCENARIOS])
    selected = parser.parse_args().scenario
    ensure_image()
    for name, demo in SCENARIOS.items():
        if selected in ('all', name):
            if demo is reboot:
                reboot()
            else:
                with guest() as vm:
                    demo(vm)
            print(name, 'PASS', flush=True)