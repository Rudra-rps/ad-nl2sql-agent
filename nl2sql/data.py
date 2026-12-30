"""Deterministic synthetic ad-performance dataset in SQLite.

All brands, products and numbers are invented. The generator is seeded, so the
same database (and therefore the same correct answers) comes out every time.
"""
from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

SEED = 42
# "Today" for every question. Fixed so that "last week" always means the same dates.
REFERENCE_DATE = date(2026, 12, 28)  # a Monday
START_DATE = date(2026, 11, 2)       # a Monday, 8 full weeks before REFERENCE_DATE
END_DATE = date(2026, 12, 27)        # the Sunday before REFERENCE_DATE

BRANDS = [
    # name, category
    ("Neemora", "skincare"),
    ("Kadak Brew", "beverages"),
    ("Loomline", "apparel"),
    ("Pebble Pets", "pet care"),
    ("Saffra Beauty", "cosmetics"),
]

PRODUCTS = {
    "Neemora": [("Neem Face Wash", 349), ("Vitamin C Serum", 699), ("Sunscreen SPF 50", 499)],
    "Kadak Brew": [("Masala Chai Tin", 299), ("Cold Brew Pack", 549), ("Filter Coffee 500g", 449)],
    "Loomline": [("Linen Kurta", 1499), ("Cotton Joggers", 999), ("Block Print Shirt", 1299)],
    "Pebble Pets": [("Grain-free Kibble 3kg", 1899), ("Chew Toy Set", 399), ("Tick Shampoo", 299)],
    "Saffra Beauty": [("Matte Lipstick", 449), ("Kajal Duo", 249), ("Glow Primer", 799)],
}

PLATFORMS = ["meta", "google", "youtube"]
FORMATS = {"meta": ["image", "video", "carousel"], "google": ["search", "display"], "youtube": ["video"]}

SCHEMA = """
CREATE TABLE brands (
    brand_id    INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    category    TEXT NOT NULL
);
CREATE TABLE products (
    product_id  INTEGER PRIMARY KEY,
    brand_id    INTEGER NOT NULL REFERENCES brands(brand_id),
    name        TEXT NOT NULL,
    price_inr   INTEGER NOT NULL
);
CREATE TABLE creatives (
    creative_id INTEGER PRIMARY KEY,
    product_id  INTEGER NOT NULL REFERENCES products(product_id),
    name        TEXT NOT NULL UNIQUE,
    platform    TEXT NOT NULL,   -- meta | google | youtube
    format      TEXT NOT NULL,   -- image | video | carousel | search | display
    launch_date TEXT NOT NULL    -- YYYY-MM-DD
);
CREATE TABLE daily_stats (
    stat_date   TEXT NOT NULL,   -- YYYY-MM-DD
    creative_id INTEGER NOT NULL REFERENCES creatives(creative_id),
    spend_inr   REAL NOT NULL,
    impressions INTEGER NOT NULL,
    clicks      INTEGER NOT NULL,
    purchases   INTEGER NOT NULL,
    revenue_inr REAL NOT NULL,
    PRIMARY KEY (stat_date, creative_id)
);
"""


def _daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def build(path: str | Path) -> Path:
    """(Re)create the SQLite database at `path` and return the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    rng = random.Random(SEED)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)

    creative_id = 0
    for brand_id, (brand, category) in enumerate(BRANDS, start=1):
        con.execute("INSERT INTO brands VALUES (?,?,?)", (brand_id, brand, category))
        for p_idx, (pname, price) in enumerate(PRODUCTS[brand]):
            product_id = brand_id * 10 + p_idx + 1
            con.execute("INSERT INTO products VALUES (?,?,?,?)", (product_id, brand_id, pname, price))
            # 3 creatives per product on a mix of platforms
            for c_idx in range(3):
                creative_id += 1
                platform = PLATFORMS[(p_idx + c_idx) % 3]
                fmt = rng.choice(FORMATS[platform])
                short = brand.split()[0].upper()[:4]
                cname = f"{short}-{pname.split()[0]}-{platform}-{fmt}-{c_idx + 1}"
                launch = START_DATE + timedelta(days=rng.randint(0, 35))
                con.execute(
                    "INSERT INTO creatives VALUES (?,?,?,?,?,?)",
                    (creative_id, product_id, cname, platform, fmt, launch.isoformat()),
                )
                # Per-creative "true" performance: CTR and conversion rate vary per creative.
                base_spend = rng.uniform(800, 6000)
                cpm = {"meta": 140, "google": 220, "youtube": 90}[platform] * rng.uniform(0.7, 1.4)
                ctr = rng.uniform(0.004, 0.03)
                cvr = rng.uniform(0.01, 0.06)
                for d in _daterange(launch, END_DATE):
                    # Some creatives fatigue: performance decays over time.
                    age = (d - launch).days
                    fatigue = max(0.4, 1 - age * rng.uniform(0.0, 0.012))
                    weekend = 1.2 if d.weekday() >= 5 else 1.0
                    spend = round(base_spend * rng.uniform(0.6, 1.4) * weekend, 2)
                    impressions = int(spend / cpm * 1000)
                    clicks = int(impressions * ctr * fatigue * rng.uniform(0.7, 1.3))
                    purchases = int(clicks * cvr * rng.uniform(0.5, 1.5))
                    revenue = round(purchases * price * rng.uniform(0.85, 1.0), 2)
                    con.execute(
                        "INSERT INTO daily_stats VALUES (?,?,?,?,?,?,?)",
                        (d.isoformat(), creative_id, spend, impressions, clicks, purchases, revenue),
                    )
    con.commit()
    con.close()
    return path


if __name__ == "__main__":
    import sys

    out = build(sys.argv[1] if len(sys.argv) > 1 else "data/ads.db")
    print(f"built {out}")
