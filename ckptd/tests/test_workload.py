import unittest

from ckptd.workload import parse_status

STATUS = """supervisor 10 workers 2
worker 0 pid 11 generation 500 shared 450 mismatched 0
worker 1 pid 12 generation 400 shared 400 mismatched 0
verdict PASS
"""


class ParseStatusTest(unittest.TestCase):
    def test_parse_status(self):
        self.assertEqual(parse_status(STATUS), {"verdict": "PASS", "generations": [500, 400]})


if __name__ == "__main__":
    unittest.main()
