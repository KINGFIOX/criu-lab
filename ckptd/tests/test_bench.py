import unittest

from ckptd.__main__ import build_parser
from ckptd.bench import MECHANISMS, selected_mechanisms


class BenchmarkSelection(unittest.TestCase):
    def select(self, *options):
        args = build_parser().parse_args(['bench', '--binary', 'mpc', '--out', 'results.csv', *options])
        return [m.name for m in selected_mechanisms(args)]

    def test_default_runs_every_mechanism(self):
        self.assertEqual(self.select(), [m.name for m in MECHANISMS])

    def test_skip_only_requested_mechanism(self):
        self.assertEqual(self.select('--skip', 'predump-read'),
                         [m.name for m in MECHANISMS if m.name != 'predump-read'])
