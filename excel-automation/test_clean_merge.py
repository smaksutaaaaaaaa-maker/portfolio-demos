import unittest
from pathlib import Path
import tempfile
import pandas as pd
import clean_merge as cm


class T(unittest.TestCase):
    def test_phone(self):
        for v in ["0501234567", "+380 50 123 45 67", "050-123-4567", "380501234567"]:
            self.assertEqual(cm.normalize_phone(v), "+380501234567")
        self.assertIsNone(cm.normalize_phone("123"))

    def test_dates(self):
        for v in ["2026-10-05", "05.10.2026", "05/10/2026", "10-05-2026"]:
            self.assertEqual(cm.parse_date(v), pd.Timestamp("2026-10-05"))
        self.assertTrue(pd.isna(cm.parse_date("31.13.2026")))

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pd.DataFrame([{"Order ID": "A-1", "Date": "2026-10-01", "Client": " ann ", "Phone": "0501234567",
                           "Service": "manicure", "Amount, UAH": 500}]).to_csv(d / "a.csv", index=False)
            pd.DataFrame([{"Order ID": "A-1", "Date": "01.10.2026", "Client": "ANN", "Phone": "050-123-4567",
                           "Service": "Manicure", "Amount, UAH": 500},
                          {"Order ID": "B-1", "Date": "bad", "Client": "x", "Phone": "1",
                           "Service": "x", "Amount, UAH": None}]).to_csv(d / "b.csv", index=False, sep=";")
            stats = cm.run(d, d / "r.xlsx")
            self.assertEqual(stats["clean rows"], 1)
            self.assertEqual(stats["duplicates removed"], 1)
            self.assertEqual(stats["rows to review"], 1)
            clean = pd.read_excel(d / "r.xlsx", "Clean data")
            self.assertEqual(clean.loc[0, "Client"], "Ann")


if __name__ == "__main__":
    unittest.main()
