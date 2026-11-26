import unittest
from solution import solve


class VisibleTests(unittest.TestCase):
    def test_reimport_keeps_total(self):
        before = [{"id": "old", "partition": "North", "amount": 10, "status": "active"}]
        batch = [{"id": "new", "partition": "North", "amount": 10,
                  "status": "active", "matches": ["old"]}]
        self.assertEqual(solve({"before": before, "batch": batch})["active_total"], 10)
