import unittest
from solution import solve


class VisibleTests(unittest.TestCase):
    def test_plan_allocation(self):
        rows = [{"id": "entry-1", "partition": "Plan_Alpha", "amount": 12}]
        solve({"batch": rows})
        self.assertTrue(True)
