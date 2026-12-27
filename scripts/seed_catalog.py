import argparse
import csv
import os
import re
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path

import psycopg

DEFAULT_FILE = Path(__file__).resolve().parent.parent / "data" / "catalog.csv"
COLUMNS = ["code", "name", "price", "currency", "stock"]
PRODUCT_IDS = uuid.UUID("2d27386c-11ac-4b4b-8d84-677b6b5b381b")
HIGHEST_STOCK = 2147483647
PRICE_LIMIT = 10**36
ORDER_DEFAULTS = {"HOST": "127.0.0.1", "PORT": "5433"}
INVENTORY_DEFAULTS = {
    "HOST": "127.0.0.1",
    "PORT": "5434",
    "DB": "inventory",
    "USER": "inventory_user",
}
ADD_MISSING_STOCK = """
    INSERT INTO inventory_items (product_id, available_quantity, updated_at)
    VALUES (%(id)s, %(stock)s, now())
    ON CONFLICT (product_id) DO NOTHING
"""
SAVE_PRODUCT = """
    INSERT INTO products (id, name, price, currency)
    VALUES (%(id)s, %(name)s, %(price)s, %(currency)s)
    ON CONFLICT (id) DO UPDATE
    SET name = EXCLUDED.name, price = EXCLUDED.price, currency = EXCLUDED.currency
"""


def find_problem(row, used_codes):
    for column in COLUMNS:
        if "\0" in row[column]:
            return f"the {column} contains a NUL character"
    code, name, price, currency, stock = (row[column] for column in COLUMNS)
    if not code:
        return "the code is empty"
    if code in used_codes:
        return f"duplicate code {code!r}"
    if not name:
        return "the name is empty"
    if not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", price):
        return f"the price {price!r} is not a plain number, use a dot for decimals"
    if price.startswith("-"):
        return f"the price {price} is negative"
    if len(price.partition(".")[2]) > 2:
        return f"the price {price} has more than 2 decimals"
    if Decimal(price) >= PRICE_LIMIT:
        return f"the price {price} is too large"
    if not re.fullmatch(r"[A-Z]{3}", currency):
        return f"the currency {currency!r} is not 3 capital letters"
    if not re.fullmatch(r"-?[0-9]+", stock):
        return f"the stock {stock!r} is not a whole number"
    if stock.startswith("-"):
        return f"the stock {stock} is negative"
    if Decimal(stock) > HIGHEST_STOCK:
        return f"the stock {stock} is above the limit of {HIGHEST_STOCK}"
    return None


def read_rows(lines):
    number = 0
    try:
        for number, cells in enumerate(csv.reader(lines, strict=True), start=1):
            cells = [cell.strip() for cell in cells]
            if any(cells):
                yield number, cells
    except csv.Error as error:
        raise ValueError(f"row {number + 1}: broken quotes ({error})")


def parse_products(lines):
    first_line = next(filter(str.strip, lines), "")
    if first_line.count(";") > first_line.count(","):
        raise ValueError("the file uses semicolons, save it with commas between the values")
    rows = read_rows(lines)
    number, header = next(rows, (1, []))
    for column in COLUMNS:
        if header.count(column) != 1:
            problem = "appears more than once" if column in header else "is missing"
            raise ValueError(f"row {number}: the column {column} {problem}")
    products = {}
    for number, cells in rows:
        if len(cells) > len(header):
            raise ValueError(f"row {number}: more values than columns")
        row = dict.fromkeys(COLUMNS, "") | dict(zip(header, cells))
        if problem := find_problem(row, products):
            raise ValueError(f"row {number}: {problem}")
        products[row["code"]] = {
            "id": uuid.uuid5(PRODUCT_IDS, row["code"]),
            "name": row["name"],
            "price": Decimal(row["price"]),
            "currency": row["currency"],
            "stock": int(row["stock"]),
        }
    if not products:
        raise ValueError("the file has no products")
    return list(products.values())


def read_products(path):
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            return parse_products(file.readlines())
    except OSError as error:
        reason = error.strerror
    except UnicodeDecodeError:
        reason = "the file is not saved as UTF-8"
    except ValueError as error:
        reason = error
    sys.exit(f"Cannot load {path}: {reason}. Nothing was written.")


def read_settings(prefix, defaults):
    settings = {
        key: os.environ.get(prefix + key) or defaults.get(key)
        for key in ("HOST", "PORT", "DB", "USER", "PASSWORD")
    }
    missing = [prefix + key for key, value in settings.items() if not value]
    if missing:
        sys.exit(f"Not set: {', '.join(missing)}. Load your .env first. Nothing was written.")
    return settings


def connect(settings):
    try:
        return psycopg.connect(
            host=settings["HOST"],
            port=settings["PORT"],
            dbname=settings["DB"],
            user=settings["USER"],
            password=settings["PASSWORD"],
            connect_timeout=10,
            autocommit=True,
        )
    except psycopg.Error as error:
        address = f"{settings['HOST']}:{settings['PORT']}/{settings['DB']}"
        sys.exit(f"Cannot connect to {address}. Nothing was written.\n{error}")


def wait_for_tables(tables, limit):
    deadline = time.monotonic() + limit
    while missing := [
        name
        for name, database in tables.items()
        if database.execute("SELECT to_regclass(%s)", [name]).fetchone() == (None,)
    ]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            names = " and ".join(f"table {name}" for name in missing)
            sys.exit(
                f"Still missing after {limit:g} seconds: {names}."
                " Check that the services have started. Nothing was written."
            )
        time.sleep(min(remaining, 0.5))


def save(products, inventory, orders):
    with inventory.transaction(), inventory.cursor() as cursor:
        cursor.executemany(ADD_MISSING_STOCK, products)
        stocked = cursor.rowcount
    with orders.transaction(), orders.cursor() as cursor:
        cursor.executemany(SAVE_PRODUCT, products)
    return stocked


def wait_limit(text):
    try:
        seconds = float(text)
    except ValueError:
        seconds = -1
    if not 0 <= seconds < float("inf"):
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of seconds from 0 up")
    return seconds


def main():
    parser = argparse.ArgumentParser(description="Load the product catalog from a CSV file.")
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT_FILE)
    parser.add_argument(
        "--wait",
        metavar="SECONDS",
        type=wait_limit,
        default=60,
        help="how long to wait for missing tables (default: %(default)s)",
    )
    arguments = parser.parse_args()
    products = read_products(arguments.path)
    inventory_settings = read_settings("INVENTORY_POSTGRES_", INVENTORY_DEFAULTS)
    order_settings = read_settings("POSTGRES_", ORDER_DEFAULTS)

    with connect(inventory_settings) as inventory, connect(order_settings) as orders:
        try:
            wait_for_tables({"inventory_items": inventory, "products": orders}, arguments.wait)
            stocked = save(products, inventory, orders)
        except psycopg.Error as error:
            sys.exit(f"The load did not finish. It is safe to run it again.\n{error}")
    print(f"Loaded {len(products)} products. Added stock for {stocked} that had none.")


if __name__ == "__main__":
    main()
