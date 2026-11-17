"""Synthetic grocery source data, built as plain Python rows (no Spark).

Every random draw comes from a Random seeded by (seed, purpose[, store, day]), so each
file is identical across runs and does not depend on how many days are generated.
A later run with more days therefore adds new POS files without changing earlier ones.
"""

import random
from datetime import date, datetime, time, timedelta
from decimal import Decimal

UNKNOWN_SKU = "SKU99999"

# Day offsets from start_date where each seeded anomaly appears.
UNKNOWN_SKU_DAY = 2
DUPLICATE_TXN_DAY = 4
MISSING_STORE_DAY = 8

CENTS = Decimal("0.01")
AVG_UNITS_PER_TXN = 5  # ~3.5 lines x ~1.4 units per line; used to size the opening count

STORE_LOCATIONS = [
    ("Vancouver", "BC"), ("Surrey", "BC"), ("Burnaby", "BC"), ("Victoria", "BC"), ("Kelowna", "BC"),
    ("Kamloops", "BC"), ("Calgary", "AB"), ("Edmonton", "AB"), ("Red Deer", "AB"), ("Lethbridge", "AB"),
    ("Saskatoon", "SK"), ("Regina", "SK"), ("Winnipeg", "MB"), ("Brandon", "MB"),
]
BANNERS = ["Northfield Market", "Northfield Express", "Northfield Fresh"]
STORE_SIZES = {"small": 80, "medium": 150, "large": 250}  # average transactions per day

# category: (shelf life in days, min unit cost, max unit cost, items)
CATEGORIES = {
    "Produce": (7, 0.40, 4.00, ["Bananas", "Gala Apples", "Romaine Lettuce", "Carrots", "Vine Tomatoes", "Avocados"]),
    "Dairy": (14, 1.00, 7.00, ["2% Milk", "Greek Yogurt", "Cheddar Cheese", "Butter", "Cream Cheese", "Eggs"]),
    "Bakery": (4, 1.00, 5.00, ["Sourdough Loaf", "Whole Wheat Bread", "Bagels", "Croissants", "Muffins"]),
    "Meat": (5, 3.00, 15.00, ["Chicken Breast", "Ground Beef", "Pork Chops", "Salmon Fillet", "Bacon"]),
    "Frozen": (180, 2.00, 9.00, ["Frozen Pizza", "Mixed Vegetables", "Ice Cream", "Fish Sticks", "Frozen Berries"]),
    "Pantry": (365, 0.80, 6.00, ["Pasta", "Rice", "Peanut Butter", "Canned Tomatoes", "Cereal", "Olive Oil"]),
    "Beverages": (270, 0.80, 6.00, ["Orange Juice", "Sparkling Water", "Cola", "Coffee Beans", "Green Tea"]),
    "Household": (730, 1.50, 12.00, ["Paper Towels", "Dish Soap", "Laundry Detergent", "Garbage Bags"]),
}
BRANDS = ["Northfield", "Prairie Gold", "Coastline", "Harvest Valley", "Maple Ridge"]
SIZES = ["Small", "Regular", "Large", "Family Size"]


def build_stores(n_stores: int, seed: int) -> list[dict]:
    rng = random.Random(f"{seed}:stores")
    stores = []
    for i in range(1, n_stores + 1):
        city, province = rng.choice(STORE_LOCATIONS)
        banner = rng.choice(BANNERS)
        stores.append({
            "store_id": f"S{i:03d}",
            "store_name": f"{banner} {city} #{i}",
            "banner": banner,
            "city": city,
            "province": province,
            "store_size": rng.choice(list(STORE_SIZES)),
        })
    return stores


def build_products(n_skus: int, seed: int) -> list[dict]:
    rng = random.Random(f"{seed}:products")
    products = []
    for i in range(1, n_skus + 1):
        category = rng.choice(list(CATEGORIES))
        shelf_life_days, min_cost, max_cost, items = CATEGORIES[category]
        unit_cost = Decimal(str(rng.uniform(min_cost, max_cost))).quantize(CENTS)
        markup = Decimal(str(rng.uniform(1.2, 1.6)))
        products.append({
            "sku": f"SKU{i:05d}",
            "product_name": f"{rng.choice(BRANDS)} {rng.choice(items)} {rng.choice(SIZES)}",
            "category": category,
            "shelf_life_days": shelf_life_days,
            "unit_cost": unit_cost,
            "unit_price": (unit_cost * markup).quantize(CENTS),
        })
    return products


def sku_weights(products: list[dict], seed: int) -> list[float]:
    """Relative sales popularity per SKU: long-tailed, so a few SKUs sell most units."""
    rng = random.Random(f"{seed}:popularity")
    return [rng.paretovariate(1.5) for _ in products]


def build_pos_day(store: dict, products: list[dict], weights: list[float], day: date, seed: int) -> list[dict]:
    rng = random.Random(f"{seed}:pos:{store['store_id']}:{day.isoformat()}")
    avg_txns = STORE_SIZES[store["store_size"]]
    n_txns = max(1, round(rng.gauss(avg_txns, avg_txns * 0.15)))
    opens_at = datetime.combine(day, time(7, 0))
    offsets = sorted(rng.randrange(15 * 3600) for _ in range(n_txns))  # open 07:00-22:00

    rows = []
    for n, offset in enumerate(offsets, start=1):
        transaction_id = f"{store['store_id']}-{day:%Y%m%d}-{n:05d}"
        sold_at = (opens_at + timedelta(seconds=offset)).isoformat()
        basket = rng.choices(products, weights=weights, k=rng.randint(1, 6))
        for line_number, product in enumerate(basket, start=1):
            rows.append({
                "transaction_id": transaction_id,
                "line_number": line_number,
                "store_id": store["store_id"],
                "sku": product["sku"],
                "quantity": rng.choices([1, 2, 3, 4], weights=[70, 20, 7, 3])[0],
                "unit_price": product["unit_price"],
                "sold_at": sold_at,
            })
    return rows


def build_pos(stores: list[dict], products: list[dict], start_date: date, days: list[date], seed: int):
    """Yield (day, store_id, rows) for each POS file on the given days.

    start_date is the first day of the simulation; anomaly days are offsets from it, so a
    later batch generates the same data for a day as the original backfill would.
    """
    weights = sku_weights(products, seed)
    store_ids = [s["store_id"] for s in stores]
    unknown_sku_store, duplicate_store, missing_store = random.Random(f"{seed}:anomalies").sample(store_ids, 3)

    for day in days:
        offset = (day - start_date).days
        for store in stores:
            store_id = store["store_id"]
            if offset == MISSING_STORE_DAY and store_id == missing_store:
                continue  # anomaly: store never sent this day's file
            rows = build_pos_day(store, products, weights, day, seed)
            if offset == UNKNOWN_SKU_DAY and store_id == unknown_sku_store:
                rows[0] = {**rows[0], "sku": UNKNOWN_SKU}  # anomaly: SKU missing from product master
            if offset == DUPLICATE_TXN_DAY and store_id == duplicate_store:
                first_txn = rows[0]["transaction_id"]
                rows += [r for r in rows if r["transaction_id"] == first_txn]  # anomaly: transaction resent
            yield day, store_id, rows


def build_day0_count(stores: list[dict], products: list[dict], start_date: date, seed: int) -> list[dict]:
    """Full count of every store x SKU at close the day before start_date: the opening on-hand baseline."""
    weights = sku_weights(products, seed)
    total_weight = sum(weights)
    count_date = (start_date - timedelta(days=1)).isoformat()

    rows = []
    for store in stores:
        rng = random.Random(f"{seed}:count:{store['store_id']}")
        store_daily_units = STORE_SIZES[store["store_size"]] * AVG_UNITS_PER_TXN
        for product, weight in zip(products, weights):
            expected_daily_units = store_daily_units * weight / total_weight
            rows.append({
                "count_date": count_date,
                "store_id": store["store_id"],
                "sku": product["sku"],
                "counted_qty": round(expected_daily_units * rng.uniform(4, 12)) + rng.randint(0, 3),
                "count_type": "FULL",
            })
    return rows
