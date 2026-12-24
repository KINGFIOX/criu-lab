import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING
from pathlib import Path

import pytest

if TYPE_CHECKING:
    from live_migrate import KataNode

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
IMAGE = 'criu-lab:ckptd'


@dataclass
class Guest:
    node: "KataNode"
    boot_id: str

    def execute(self, action):
        subprocess.run(['docker', 'exec', '-w', '/lab', self.node.name, 'python3', '-u',
                        'guest.py', action], check=True, timeout=180)


def prepare_image(lab, rebuild):
    if not rebuild and lab.run_local(['docker', 'image', 'ls', '-q', IMAGE]).strip():
        return
    with tempfile.TemporaryDirectory() as tmp:
        lab.stage_build_context(Path(tmp))
        shutil.copy(HERE / 'Dockerfile', tmp)
        subprocess.run(['docker', 'build', '-t', IMAGE, tmp], check=True)


def payload():
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w') as tar:
        tar.add(HERE / 'guest.py', 'guest.py')
        for path in (REPO / 'ckptd/ckptd').glob('*.py'):
            tar.add(path, 'ckptd/' + path.name)
    return data.getvalue()


@contextmanager
def guest(lab, bundle):
    cid = lab.run_local(['docker', 'run', '-d', '--network', 'none', *lab.KATA_RUN_FLAGS,
                     IMAGE, 'sleep', 'infinity']).strip()
    try:
        vm = lab.KataNode(cid)
        boot = vm.run('cat', '/proc/sys/kernel/random/boot_id').strip()
        if boot == Path('/proc/sys/kernel/random/boot_id').read_text().strip():
            raise RuntimeError('Expected a separate guest kernel')
        print(cid[:12], vm.run('uname', '-r').strip(), boot, flush=True)
        subprocess.run(['docker', 'exec', '-i', cid, 'tar', '-C', '/lab', '-xf', '-'],
                       input=bundle, check=True)
        yield Guest(vm, boot)
    finally:
        lab.run_local(['docker', 'rm', '-f', cid])


@pytest.fixture(scope='session')
def kata(pytestconfig):
    if sys.version_info < (3, 12):
        pytest.fail('The Kata E2E suite requires Python 3.12 or newer')
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(REPO / 'workload/live-migration'))
        import live_migrate as lab
    prepare_image(lab, pytestconfig.getoption('--rebuild-kata'))
    return partial(guest, lab, payload())
