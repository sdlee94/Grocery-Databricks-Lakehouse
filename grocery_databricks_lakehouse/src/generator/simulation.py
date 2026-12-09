"""Day-by-day stock simulation that produces every landing file.

The only state is true on-hand stock per store x SKU (as lots with an expiry date) and the
DC shipments in transit. Each day, in order:
  1. receive DC shipments due today, and supplier deliveries (bakery and dairy)
  2. sell, capped by on-hand stock: a stock-out loses the sale
  3. write off expired stock and random damage
  4. ship from the DC for SKUs below their reorder point, arriving in 1-3 days
  5. on count days, count one rotating category per store at close

Random draws are seeded by (seed, purpose, store, day), never by a shared stream, so a simulation
saved after one run and resumed in the next produces the same days as one long run. Each file is emitted on the day it lands: usually its business date,
later for the late-file and out-of-order anomalies, and at the end of a deliveries batch.
"""

import math
import random
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import accumulate
from statistics import NormalDist

from generator import data

UNKNOWN_SKU = "SKU99999"

# Categories replenished by direct supplier delivery instead of the DC.
DSD_SUPPLIERS = {"Bakery": "Golden Crust Bakery", "Dairy": "Prairie Dairy Co-op"}
DSD_VISIT_RATE = 0.6  # chance a supplier visits a store on a given day
MAX_DELIVERY_BATCH_DAYS = 3  # one deliveries file covers 1-3 days
TARGET_COVER_DAYS = 10  # stock target in days of demand, capped by shelf life
MAX_LEAD_DAYS = 3  # DC shipments arrive 1-3 days after shipping
SERVICE_LEVEL = 0.7  # chance stock at the reorder point covers demand until the next delivery
MAX_DAILY_DAMAGES = 3  # per store
COUNT_DAY_OFFSET = 6  # cycle counts at close on day offsets 6, 13, 20, ...
PRODUCT_CHANGE_DAY = 7  # offset of the second product extract (one cost and one category change)

# Each anomaly type first appears on a fixed offset inside the default 14-day backfill, so every
# backfill contains one of each; from RANDOM_FROM_DAY on, each type fires at ANOMALY_RATE per day.
FIRST_OCCURRENCE = {
    "unknown_sku": 2,
    "resent_transaction": 4,
    "partial_count": 6,  # must be a count day
    "missing_pos_file": 8,
    "out_of_order_shipment": 10,  # SHIPPED events land on day 14, after their RECEIVED events
    "late_pos_file": 12,  # lands on day 14, the first day after the backfill
}
RANDOM_FROM_DAY = 14
ANOMALY_RATE = 0.02
LATE_FILE_DAYS = 2
OUT_OF_ORDER_DAYS = 4  # longer than the 3-day max lead time, so RECEIVED always lands first


@dataclass(frozen=True)
class LandingFile:
    path: str  # relative to the landing root, e.g. "pos/pos_2025-11-19_S001.csv"
    rows: list[dict]


@dataclass(frozen=True)
class Policy:
    reorder_point: int
    order_up_to: int


def on_hand(lots: list[list]) -> int:
    return sum(qty for _, qty in lots)


def add_lot(lots: list[list], expiry: date, qty: int) -> None:
    lots.append([expiry, qty])
    lots.sort()


def take(lots: list[list], qty: int) -> int:
    """Remove up to qty units, earliest expiry first. Returns the units taken."""
    taken = 0
    while lots and taken < qty:
        n = min(lots[0][1], qty - taken)
        lots[0][1] -= n
        taken += n
        if lots[0][1] == 0:
            lots.pop(0)
    return taken


class Simulation:
    """The simulation from start_date. run() continues from next_day, so an instance can be saved and resumed."""

    def __init__(self, stores: list[dict], products: list[dict], start_date: date, seed: int):
        self.stores = stores
        self.products = products
        self.start = start_date
        self.seed = seed
        self.store_ids = [s["store_id"] for s in stores]
        self.weights = data.sku_weights(products, seed)
        self.cum_weights = list(accumulate(self.weights))
        self.shelf_life = {p["sku"]: p["shelf_life_days"] for p in products}
        self.dc_products = [p for p in products if p["category"] not in DSD_SUPPLIERS]

        self.policy: dict[tuple[str, str], Policy] = {}
        self.stock: dict[tuple[str, str], list[list]] = {}  # lots as [expiry, qty], earliest expiry first
        self.in_transit: dict[date, list[dict]] = defaultdict(list)  # arrival date -> shipments
        self.in_transit_qty: Counter = Counter()  # (store_id, sku) -> units shipped, not yet received
        self.shipment_events: dict[date, list[dict]] = defaultdict(list)  # landing date -> event rows
        self.landing: dict[date, list[LandingFile]] = defaultdict(list)  # landing date -> files
        self.delivery_batch: list[dict] = []
        self.delivery_batch_start = start_date
        self.anomalies: list[dict] = []  # every anomaly applied, for tests and silver checks
        self.units: Counter = Counter()  # demanded, sold, expired and damaged units, for realism checks
        self.next_day = start_date  # first day not yet simulated

    def run(self, end_date: date) -> Iterator[tuple[date, list[LandingFile]]]:
        """Yield (day, files landing that day) from next_day to end_date. Day-0 files come with the first day."""
        while self.next_day <= end_date:
            day = self.next_day
            opening = self.opening_files() if day == self.start else []
            self.simulate_day(day)
            self.next_day = day + timedelta(days=1)
            yield day, opening + self.landing.pop(day, [])

    def opening_files(self) -> list[LandingFile]:
        day0 = self.start - timedelta(days=1)
        return [
            LandingFile(f"products/products_{day0}.parquet", self.product_extract(self.products, day0)),
            LandingFile(f"stores/stores_{day0}.parquet", [{**s, "extract_date": day0} for s in self.stores]),
            LandingFile(f"cycle_counts/cycle_count_{day0}.csv", self.open_stock(day0)),
        ]

    def open_stock(self, count_date: date) -> list[dict]:
        """Set reorder policies and opening stock; return the day-0 full count."""
        total_weight = sum(self.weights)
        rows = []
        for store in self.stores:
            rng = random.Random(f"{self.seed}:opening:{store['store_id']}")
            store_daily_units = data.STORE_SIZES[store["store_size"]] * data.AVG_UNITS_PER_TXN
            for product, weight in zip(self.products, self.weights):
                key = (store["store_id"], product["sku"])
                self.policy[key] = self.reorder_policy(
                    store_daily_units * weight / total_weight, product["shelf_life_days"]
                )
                qty = round(self.policy[key].order_up_to * rng.uniform(0.6, 1.0))
                expiry = self.start + timedelta(days=rng.randrange(product["shelf_life_days"]))
                self.stock[key] = [[expiry, qty]] if qty else []
                rows.append(
                    {
                        "count_date": count_date.isoformat(),
                        "store_id": store["store_id"],
                        "sku": product["sku"],
                        "counted_qty": qty,
                        "count_type": "FULL",
                    }
                )
        return rows

    @staticmethod
    def reorder_policy(daily: float, shelf_life: int) -> Policy:
        """Reorder when stock may not last until the next delivery; top up by up to TARGET_COVER_DAYS of
        demand, but for perishables no more than sells before it expires."""
        reorder_point = max(1, demand_quantile(daily * (MAX_LEAD_DAYS + 1), SERVICE_LEVEL))
        sellable = daily * (shelf_life - 1)
        top_up = round(daily * min(TARGET_COVER_DAYS, shelf_life - 1))
        if shelf_life <= 30:
            top_up = min(top_up, math.floor(sellable) + 1 - reorder_point)
        return Policy(reorder_point, max(reorder_point, reorder_point + top_up))

    def simulate_day(self, day: date) -> None:
        offset = (day - self.start).days
        anomaly_store = {kind: self.anomaly_store(kind, offset) for kind in FIRST_OCCURRENCE}

        self.receive_shipments(day)
        for store_id in self.store_ids:
            self.delivery_batch += self.deliver(store_id, day)
        for store in self.stores:
            self.sell(store, day, anomaly_store)
        for store_id in self.store_ids:
            self.landing[day].append(
                LandingFile(f"write_offs/write_offs_{day}_{store_id}.csv", self.write_off(store_id, day))
            )
        self.ship(day, anomaly_store["out_of_order_shipment"])
        if offset % 7 == COUNT_DAY_OFFSET:
            self.count(day, offset, anomaly_store["partial_count"])
        if offset == PRODUCT_CHANGE_DAY:
            self.landing[day].append(LandingFile(f"products/products_{day}.parquet", self.changed_products(day)))

        self.landing[day].append(LandingFile(f"shipments/shipments_{day}.csv", self.shipment_events.pop(day, [])))
        if self.delivery_batch_ends(day):
            path = f"deliveries/deliveries_{self.delivery_batch_start}_{day}.csv"
            self.landing[day].append(LandingFile(path, self.delivery_batch))
            self.delivery_batch, self.delivery_batch_start = [], day + timedelta(days=1)

    def anomaly_store(self, kind: str, offset: int) -> str | None:
        """The store an anomaly hits on this day, or None."""
        rng = random.Random(f"{self.seed}:anomaly:{kind}:{offset}")
        if offset == FIRST_OCCURRENCE[kind] or (offset >= RANDOM_FROM_DAY and rng.random() < ANOMALY_RATE):
            return rng.choice(self.store_ids)
        return None

    def log(self, day: date, kind: str, store_id: str, detail: str) -> None:
        self.anomalies.append({"day": day, "anomaly": kind, "store_id": store_id, "detail": detail})

    def receive_shipments(self, day: date) -> None:
        for shipment in self.in_transit.pop(day, []):
            for line_number, sku, qty in shipment["lines"]:
                key = (shipment["store_id"], sku)
                add_lot(self.stock[key], day + timedelta(days=self.shelf_life[sku] - 1), qty)
                self.in_transit_qty[key] -= qty
                self.shipment_events[day].append(shipment_event(shipment, line_number, sku, qty, "RECEIVED", day))

    def deliver(self, store_id: str, day: date) -> list[dict]:
        """Supplier deliveries, received in the morning: top up SKUs below their reorder point."""
        rows = []
        for category, supplier in DSD_SUPPLIERS.items():
            if random.Random(f"{self.seed}:delivery:{category}:{store_id}:{day}").random() > DSD_VISIT_RATE:
                continue
            for product in (p for p in self.products if p["category"] == category):
                key = (store_id, product["sku"])
                have = on_hand(self.stock[key])
                if have < self.policy[key].reorder_point:
                    qty = self.policy[key].order_up_to - have
                    add_lot(self.stock[key], day + timedelta(days=product["shelf_life_days"] - 1), qty)
                    rows.append(
                        {
                            "delivery_id": f"DL-{store_id}-{day:%Y%m%d}-{category[:3].upper()}",
                            "store_id": store_id,
                            "sku": product["sku"],
                            "quantity": qty,
                            "delivered_date": day.isoformat(),
                            "supplier": supplier,
                        }
                    )
        return rows

    def sell(self, store: dict, day: date, anomaly_store: dict) -> None:
        store_id = store["store_id"]
        rows = []
        n_txns = 0
        for sold_at, lines in data.pos_demand(store, self.products, self.cum_weights, day, self.seed):
            sold = [(p, n) for p, qty in lines if (n := take(self.stock[(store_id, p["sku"])], qty))]
            self.units["demanded"] += sum(qty for _, qty in lines)
            self.units["sold"] += sum(n for _, n in sold)
            if not sold:
                continue  # every item out of stock: the customer leaves without buying
            n_txns += 1
            transaction_id = f"{store_id}-{day:%Y%m%d}-{n_txns:05d}"
            for line_number, (product, qty) in enumerate(sold, start=1):
                rows.append(
                    {
                        "transaction_id": transaction_id,
                        "line_number": line_number,
                        "store_id": store_id,
                        "sku": product["sku"],
                        "quantity": qty,
                        "unit_price": product["unit_price"],
                        "sold_at": sold_at,
                    }
                )

        # Anomalies change what is recorded, never the stock: the sales still happened.
        if anomaly_store["unknown_sku"] == store_id:
            self.log(day, "unknown_sku", store_id, f"{rows[0]['transaction_id']} line 1 recorded as {UNKNOWN_SKU}")
            rows[0] = {**rows[0], "sku": UNKNOWN_SKU}
        if anomaly_store["resent_transaction"] == store_id:
            first_txn = rows[0]["transaction_id"]
            rows += [r for r in rows if r["transaction_id"] == first_txn]
            self.log(day, "resent_transaction", store_id, f"{first_txn} sent twice")
        if anomaly_store["missing_pos_file"] == store_id:
            self.log(day, "missing_pos_file", store_id, "POS file never sent")
            return
        lands_on = day
        if anomaly_store["late_pos_file"] == store_id:
            lands_on += timedelta(days=LATE_FILE_DAYS)
            self.log(day, "late_pos_file", store_id, f"POS file lands on {lands_on}")
        self.landing[lands_on].append(LandingFile(f"pos/pos_{day}_{store_id}.csv", rows))

    def write_off(self, store_id: str, day: date) -> list[dict]:
        """Write off stock that expires today, plus a few damaged units."""
        totals = Counter()
        for product in self.products:
            lots = self.stock[(store_id, product["sku"])]
            expired = sum(qty for expiry, qty in lots if expiry <= day)
            if expired:
                totals[(product["sku"], "EXPIRY")] += expired
                self.units["expired"] += expired
                lots[:] = [lot for lot in lots if lot[0] > day]

        rng = random.Random(f"{self.seed}:damage:{store_id}:{day}")
        for _ in range(rng.randint(0, MAX_DAILY_DAMAGES)):
            sku = rng.choice(self.products)["sku"]
            if take(self.stock[(store_id, sku)], 1):
                totals[(sku, "DAMAGE")] += 1
                self.units["damaged"] += 1

        return [
            {"store_id": store_id, "sku": sku, "quantity": qty, "reason": reason, "write_off_date": day.isoformat()}
            for (sku, reason), qty in sorted(totals.items())
        ]

    def ship(self, day: date, out_of_order_store: str | None) -> None:
        """DC shipments: one per store per day, for SKUs whose stock plus in-transit is below the reorder point."""
        shipments = []
        for store_id in self.store_ids:
            lines = []
            for product in self.dc_products:
                key = (store_id, product["sku"])
                position = on_hand(self.stock[key]) + self.in_transit_qty[key]
                if position < self.policy[key].reorder_point:
                    qty = self.policy[key].order_up_to - position
                    lines.append((len(lines) + 1, product["sku"], qty))
                    self.in_transit_qty[key] += qty
            if lines:
                lead_days = random.Random(f"{self.seed}:lead_time:{store_id}:{day}").randint(1, MAX_LEAD_DAYS)
                shipment = {
                    "shipment_id": f"SH-{store_id}-{day:%Y%m%d}",
                    "store_id": store_id,
                    "ship_date": day,
                    "lines": lines,
                }
                self.in_transit[day + timedelta(days=lead_days)].append(shipment)
                shipments.append(shipment)

        delayed = None
        if out_of_order_store and shipments:
            delayed = next((s for s in shipments if s["store_id"] == out_of_order_store), shipments[0])
            lands_on = day + timedelta(days=OUT_OF_ORDER_DAYS)
            self.log(
                day,
                "out_of_order_shipment",
                delayed["store_id"],
                f"{delayed['shipment_id']} SHIPPED events land on {lands_on}, after RECEIVED",
            )
        for shipment in shipments:
            lands_on = day + timedelta(days=OUT_OF_ORDER_DAYS) if shipment is delayed else day
            self.shipment_events[lands_on] += [
                shipment_event(shipment, line_number, sku, qty, "SHIPPED", day)
                for line_number, sku, qty in shipment["lines"]
            ]

    def count(self, day: date, offset: int, partial_store: str | None) -> None:
        """Each store counts one category at close, rotating weekly through the categories it stocks."""
        categories = [c for c in data.CATEGORIES if any(p["category"] == c for p in self.products)]
        rows = []
        for i, store_id in enumerate(self.store_ids):
            category = categories[(offset // 7 + i) % len(categories)]
            store_rows = [
                {
                    "count_date": day.isoformat(),
                    "store_id": store_id,
                    "sku": p["sku"],
                    "counted_qty": on_hand(self.stock[(store_id, p["sku"])]),
                    "count_type": "CYCLE",
                }
                for p in self.products
                if p["category"] == category
            ]
            if store_id == partial_store and store_rows:
                kept = len(store_rows) // 2
                self.log(day, "partial_count", store_id, f"{category}: {kept} of {len(store_rows)} SKUs counted")
                store_rows = store_rows[:kept]
            rows += store_rows
        self.landing[day].append(LandingFile(f"cycle_counts/cycle_count_{day}.csv", rows))

    def changed_products(self, day: date) -> list[dict]:
        """Product extract with one cost increase and one recategorisation (both among DC-replenished SKUs)."""
        rng = random.Random(f"{self.seed}:product_change")
        cost_change, category_change = rng.sample(self.dc_products, 2)
        new_category = rng.choice(
            [c for c in data.CATEGORIES if c not in DSD_SUPPLIERS and c != category_change["category"]]
        )
        products = []
        for p in self.products:
            if p is cost_change:
                p = {**p, "unit_cost": (p["unit_cost"] * Decimal("1.10")).quantize(data.CENTS)}
            elif p is category_change:
                p = {**p, "category": new_category}
            products.append(p)
        return self.product_extract(products, day)

    @staticmethod
    def product_extract(products: list[dict], extract_date: date) -> list[dict]:
        return [{**p, "extract_date": extract_date} for p in products]

    def delivery_batch_ends(self, day: date) -> bool:
        """A deliveries file closes when the next day starts a new batch: at random, or after the max batch length."""
        next_offset = (day - self.start).days + 1
        batch_days = (day - self.delivery_batch_start).days + 1
        rng = random.Random(f"{self.seed}:delivery_batch:{next_offset}")
        return batch_days >= MAX_DELIVERY_BATCH_DAYS or rng.random() < 0.5


def demand_quantile(mean: float, p: float) -> int:
    """Smallest stock level that covers Poisson demand with the given mean with probability p."""
    if mean > 30:  # normal approximation; exp(-mean) underflows for large means
        return math.ceil(mean + NormalDist().inv_cdf(p) * math.sqrt(mean))
    k, term = 0, math.exp(-mean)
    cdf = term
    while cdf < p:
        k += 1
        term *= mean / k
        cdf += term
    return k


def shipment_event(shipment: dict, line_number: int, sku: str, qty: int, event_type: str, event_date: date) -> dict:
    return {
        "shipment_id": shipment["shipment_id"],
        "line_number": line_number,
        "store_id": shipment["store_id"],
        "sku": sku,
        "quantity": qty,
        "event_type": event_type,
        "event_date": event_date.isoformat(),
        "ship_date": shipment["ship_date"].isoformat(),
        "received_date": event_date.isoformat() if event_type == "RECEIVED" else "",
    }
