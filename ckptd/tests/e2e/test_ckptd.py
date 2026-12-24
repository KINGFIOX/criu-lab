import csv

import pytest

from ckptd.bench import MECHANISMS

pytestmark = pytest.mark.e2e


def test_periodic_retention_and_latest_restore(kata):
    with kata() as vm:
        vm.execute('periodic')


def test_rollback_by_time_and_sequence(kata):
    with kata() as vm:
        vm.execute('rollback')


def test_transfer_merged_checkpoint(kata):
    with kata() as src, kata() as dst:
        assert src.boot_id != dst.boot_id
        src.execute('transfer')
        path = '/lab/store/000003'
        dst.node.run('mkdir', '-p', path)
        src.node.push_dir(path, dst.node)
        dst.execute('receive')


@pytest.fixture(scope='module')
def benchmark(kata):
    with kata() as vm:
        vm.execute('bench')
        data = vm.node.run('cat', '/lab/results.csv')
        skipped = vm.node.shell('if test -f /lab/skipped; then cat /lab/skipped; fi').strip()
    rows = list(csv.DictReader(data.splitlines()))
    assert skipped in ('', 'predump-read')
    assert [r['mechanism'] for r in rows] == [m.name for m in MECHANISMS if m.name != skipped]
    return {r['mechanism']: r for r in rows}


@pytest.mark.parametrize('mechanism', MECHANISMS, ids=lambda m: m.name)
def test_bench(benchmark, mechanism):
    if mechanism.name not in benchmark:
        pytest.skip('Guest kernel lacks process_vm_readv (CONFIG_CROSS_MEMORY_ATTACH)')
    row = benchmark[mechanism.name]
    assert row['verdict'] == 'PASS'
    assert row['continuity'] == 'True'
    assert int(row['rounds']) == len(mechanism.rounds)
    assert int(row['image_bytes']) > 0
