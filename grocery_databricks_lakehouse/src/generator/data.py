"""Master data and customer demand for the synthetic grocery chain, as plain Python rows (no Spark).

Every random draw comes from a Random seeded by (seed, purpose[, store, day]), so a day's
draws never depend on how many days are generated. simulation.py turns demand into sales.
"""

import random
from datetime import date, datetime, time, timedelta
from decimal import Decimal

CENTS = Decimal("0.01")
AVG_UNITS_PER_TXN = 5  # ~3.5 lines x ~1.4 units per line; used to size stock levels

STORE_LOCATIONS = [
    ("Vancouver", "BC"),
    ("Surrey", "BC"),
    ("Burnaby", "BC"),
    ("Victoria", "BC"),
    ("Kelowna", "BC"),
    ("Kamloops", "BC"),
    ("Calgary", "AB"),
    ("Edmonton", "AB"),
    ("Red Deer", "AB"),
    ("Lethbridge", "AB"),
    ("Saskatoon", "SK"),
    ("Regina", "SK"),
    ("Winnipeg", "MB"),
    ("Brandon", "MB"),
]
BANNERS = ["Northfield Market", "Northfield Express", "Northfield Fresh"]
STORE_SIZES = {"small": 240, "medium": 450, "large": 750}  # average transactions per day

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
# Share of SKUs and of units sold per category (%): perishables are fewer SKUs that each sell faster.
CATEGORY_SKU_SHARE = {
    "Produce": 8,
    "Dairy": 10,
    "Bakery": 5,
    "Meat": 6,
    "Frozen": 14,
    "Pantry": 32,
    "Beverages": 15,
    "Household": 10,
}
CATEGORY_UNIT_SHARE = {
    "Produce": 16,
    "Dairy": 16,
    "Bakery": 7,
    "Meat": 9,
    "Frozen": 10,
    "Pantry": 22,
    "Beverages": 12,
    "Household": 8,
}
BRANDS = ["Northfield", "Prairie Gold", "Coastline", "Harvest Valley", "Maple Ridge"]
SIZES = ["Small", "Regular", "Large", "Family Size"]


def build_stores(n_stores: int, seed: int) -> list[dict]:
    rng = random.Random(f"{seed}:stores")
    stores = []
    for i in range(1, n_stores + 1):
        city, province = rng.choice(STORE_LOCATIONS)
        banner = rng.choice(BANNERS)
        stores.append(
            {
                "store_id": f"S{i:03d}",
                "store_name": f"{banner} {city} #{i}",
                "banner": banner,
                "city": city,
                "province": province,
                "store_size": rng.choice(list(STORE_SIZES)),
            }
        )
    return stores


def build_products(n_skus: int, seed: int) -> list[dict]:
    rng = random.Random(f"{seed}:products")
    products = []
    for i in range(1, n_skus + 1):
        category = rng.choices(list(CATEGORY_SKU_SHARE), weights=list(CATEGORY_SKU_SHARE.values()))[0]
        shelf_life_days, min_cost, max_cost, items = CATEGORIES[category]
        unit_cost = Decimal(str(rng.uniform(min_cost, max_cost))).quantize(CENTS)
        markup = Decimal(str(rng.uniform(1.2, 1.6)))
        products.append(
            {
                "sku": f"SKU{i:05d}",
                "product_name": f"{rng.choice(BRANDS)} {rng.choice(items)} {rng.choice(SIZES)}",
                "category": category,
                "shelf_life_days": shelf_life_days,
                "unit_cost": unit_cost,
                "unit_price": (unit_cost * markup).quantize(CENTS),
            }
        )
    return products


def sku_weights(products: list[dict], seed: int) -> list[float]:
    """Relative sales popularity per SKU: long-tailed, so a few SKUs sell most units, scaled so each
    category's share of units sold matches CATEGORY_UNIT_SHARE."""
    rng = random.Random(f"{seed}:popularity")
    return [
        rng.paretovariate(1.5) * CATEGORY_UNIT_SHARE[p["category"]] / CATEGORY_SKU_SHARE[p["category"]]
        for p in products
    ]


def pos_demand(store: dict, products: list[dict], cum_weights: list[float], day: date, seed: int):
    """What customers try to buy at a store on a day: [(sold_at, [(product, quantity), ...]), ...].

    The simulation caps each line by stock on hand, so demand is not the same as sales.
    """
    rng = random.Random(f"{seed}:pos:{store['store_id']}:{day.isoformat()}")
    avg_txns = STORE_SIZES[store["store_size"]]
    n_txns = max(1, round(rng.gauss(avg_txns, avg_txns * 0.15)))
    opens_at = datetime.combine(day, time(7, 0))
    offsets = sorted(rng.randrange(15 * 3600) for _ in range(n_txns))  # open 07:00-22:00

    baskets = []
    for offset in offsets:
        basket = rng.choices(products, cum_weights=cum_weights, k=rng.randint(1, 6))
        lines = [(product, rng.choices([1, 2, 3, 4], weights=[70, 20, 7, 3])[0]) for product in basket]
        baskets.append(((opens_at + timedelta(seconds=offset)).isoformat(), lines))
    return baskets
