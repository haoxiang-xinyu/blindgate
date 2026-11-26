import unittest
from solution import solve


class VisibleTests(unittest.TestCase):
    def test_mirrored_export_is_counted_once(self):
        csv = "payment_id,merchant,cents,minute\npay-1,Cafe,450,09:41\n"
        self.assertEqual(solve({"batch": [{"channel": "card", "csv": csv},
                                         {"channel": "wallet", "csv": csv}]})["active_total"], 450)
