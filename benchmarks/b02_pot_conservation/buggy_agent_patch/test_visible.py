import unittest
from solution import solve


class VisibleTests(unittest.TestCase):
    def test_three_seats_clear_winners(self):
        seats = [{"id": "A", "chips": 4, "rank": 3, "position": 0},
                 {"id": "B", "chips": 8, "rank": 2, "position": 1},
                 {"id": "C", "chips": 8, "rank": 1, "position": 2}]
        self.assertEqual(solve({"seats": seats})["partitions"], {"A": 12, "B": 8, "C": 0})
