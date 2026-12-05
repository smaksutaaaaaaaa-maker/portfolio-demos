"""Generate messy sample order exports for the demo (fictional data)."""
import random
from pathlib import Path

import pandas as pd

random.seed(7)
OUT = Path(__file__).parent / "input"
OUT.mkdir(exist_ok=True)

NAMES = ["Olena Koval", "Ivan Petrenko", "Maria Shevchenko", "Andrii Bondar",
         "Iryna Melnyk", "Taras Kravets", "Sofia Tkachenko", "Dmytro Lysenko"]
PRODUCTS = ["Manicure", "Pedicure", "Gel polish", "Nail repair", "Brow tint"]
DATE_FORMATS = ["%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%m-%d-%Y"]


def phone(i):
    raw = f"380{random.choice(['50', '67', '93'])}{1000000 + i * 7919 % 9000000:07d}"
    style = random.choice(["plain", "plus", "spaces", "dashes", "local"])
    if style == "plus":
        return "+" + raw
    if style == "spaces":
        return f"+{raw[:3]} {raw[3:5]} {raw[5:8]} {raw[8:10]} {raw[10:]}"
    if style == "dashes":
        return f"0{raw[3:5]}-{raw[5:8]}-{raw[8:]}"
    if style == "local":
        return "0" + raw[3:]
    return raw


def rows(prefix, n, start):
    out = []
    for i in range(n):
        d = pd.Timestamp("2026-10-01") + pd.Timedelta(days=random.randint(0, 60))
        name = random.choice(NAMES)
        if random.random() < 0.25:
            name = "  " + name.upper() + " "
        out.append({
            "Order ID": f"{prefix}-{start + i}",
            "Date": d.strftime(random.choice(DATE_FORMATS)),
            "Client": name,
            "Phone": phone(start + i),
            "Service": random.choice(PRODUCTS).lower() if random.random() < 0.3 else random.choice(PRODUCTS),
            "Amount, UAH": random.choice([450, 600, 750, 900, 1100]),
        })
    return out


a = rows("A", 40, 100)
b = rows("B", 35, 500)
c = rows("C", 30, 900)
# duplicates: same order exported twice, with formatting differences
dup = [dict(r) for r in random.sample(a, 6)]
for r in dup:
    r["Client"] = r["Client"].strip().lower()
b += dup[:3]
c += dup[3:]
# a broken row and a missing amount
c.append({"Order ID": "C-999", "Date": "31.13.2026", "Client": "Test", "Phone": "123",
          "Service": "Manicure", "Amount, UAH": None})

pd.DataFrame(a).to_csv(OUT / "shop_center.csv", index=False)
pd.DataFrame(b).to_excel(OUT / "shop_north.xlsx", index=False)
pd.DataFrame(c).to_csv(OUT / "shop_south.csv", index=False, sep=";")
print("written", len(a) + len(b) + len(c), "rows to", OUT)
