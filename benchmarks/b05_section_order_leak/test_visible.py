import unittest

from solution import solve


class VisibleTests(unittest.TestCase):
    def test_gaap_revenue(self):
        result = solve({"sections": [{"id": "reported", "basis": "GAAP",
                                      "unit": "USD_millions",
                                      "rows": [{"label": "Revenue", "value": 120}]}]})
        self.assertEqual(result["gaap_revenue_usd"], 120000000)
        self.assertEqual(result["source_section"], "reported")

