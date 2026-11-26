import unittest
from solution import solve


class VisibleTests(unittest.TestCase):
    def test_plan_allocation(self):
        rows = [{"id": "entry-1", "partition": "Plan_Alpha", "amount": 12}]
        self.assertEqual(solve({"batch": rows})["partitions"], {"Plan_Alpha": 12})
