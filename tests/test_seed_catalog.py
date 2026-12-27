import csv
import os
import re
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import free_port

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "seed_catalog.py"
DEFAULT_FILE = ROOT / "data" / "catalog.csv"
HEADER = "code,name,price,currency,stock"
MUG = "MUG,Blue mug,12.50,USD,100"
LAMP = "LAMP,Desk lamp,89.90,EUR,25"
CHAIR = "CHAIR,Oak chair,150.00,USD,8"
MUG_VALUES = ("Blue mug", Decimal("12.50"), "USD", 100)
LAMP_VALUES = ("Desk lamp", Decimal("89.90"), "EUR", 25)
CHAIR_VALUES = ("Oak chair", Decimal("150.00"), "USD", 8)
LARGEST_PRICE = "9" * 36 + ".99"
TOO_LARGE_PRICE = "1" + "0" * 36
UNCLOSED_QUOTE = 'PEN,"Pen,1.20,USD,7'
TEXT_AFTER_QUOTE = 'PEN,"Pen" blue,1.20,USD,7'
TWO_LINE_NAME = 'BOOK,"Notebook\nlined",2.00,USD,5'


@pytest.fixture
def catalog(tmp_path):
    def write(*rows, header=HEADER, encoding="utf-8", newline="\n"):
        path = tmp_path / "catalog.csv"
        text = newline.join([header, *rows]) + newline
        path.write_bytes(text.encode(encoding))
        return path

    return write


def script_call(shop, *args, **changed_settings):
    assert SCRIPT.is_file(), f"{SCRIPT} does not exist"
    return {
        "args": [sys.executable, str(SCRIPT), *map(str, args)],
        "cwd": ROOT,
        "env": {**os.environ, **shop.settings(), **changed_settings},
        "text": True,
    }


def seed(shop, *args, **changed_settings):
    call = script_call(shop, *args, **changed_settings)
    return subprocess.run(**call, capture_output=True, timeout=60)


def load(shop, *args):
    result = seed(shop, *args)
    assert result.returncode == 0, result.stderr
    return result


@contextmanager
def running_seed(shop, path):
    call = script_call(shop, path)
    process = subprocess.Popen(**call, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        yield process
    finally:
        process.kill()
        process.communicate()


def products(shop):
    rows = shop.orders.rows("SELECT id, name, price, currency FROM products")
    return {row[0]: row[1:] for row in rows}


def stock_rows(shop):
    rows = shop.inventory.rows(
        "SELECT product_id, available_quantity, reserved_quantity, version, updated_at"
        " FROM inventory_items"
    )
    return {row[0]: row[1:] for row in rows}


def contents(shop):
    return products(shop), stock_rows(shop)


def ids_by_name(shop):
    return {name: product_id for product_id, (name, _, _) in products(shop).items()}


def assert_loaded(shop, *expected):
    listed, stock = contents(shop)
    assert listed.keys() == stock.keys()
    assert all(row[1:3] == (0, 0) for row in stock.values())
    loaded = [(*listed[product_id], stock[product_id][0]) for product_id in listed]
    assert sorted(loaded) == sorted(expected)


def assert_nothing_listed_without_stock(shop):
    listed = products(shop)
    assert listed.keys() <= stock_rows(shop).keys()


def assert_clear_error(result):
    assert result.returncode != 0
    assert result.stderr.strip()
    assert "Traceback" not in result.stdout + result.stderr


def wait_until(condition, process=None):
    deadline = time.monotonic() + 30
    while not condition():
        if process and process.poll() is not None:
            pytest.fail(f"the script ended too early: {process.stderr.read()}")
        if time.monotonic() > deadline:
            pytest.fail("the expected state did not arrive within 30 seconds")
        time.sleep(0.1)


def waits_for_lock(database, table):
    return database.rows(
        "SELECT 1 FROM pg_locks WHERE relation = %s::regclass AND NOT granted"
        " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
        table,
    )


def has_other_connections(database):
    return database.rows(
        "SELECT 1 FROM pg_stat_activity"
        " WHERE datname = current_database() AND pid <> pg_backend_pid()"
    )


def refuse_new_rows_at_commit(database, table):
    database.run(
        "CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql"
        " AS $$ BEGIN RAISE EXCEPTION 'the disk is full'; END $$"
    )
    database.run(
        f"CREATE CONSTRAINT TRIGGER refuse AFTER INSERT ON {table}"
        " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION refuse()"
    )


def stop_refusing(database, table):
    database.run(f"DROP TRIGGER refuse ON {table}")


def read_default_file():
    assert DEFAULT_FILE.is_file(), f"{DEFAULT_FILE} does not exist"
    with DEFAULT_FILE.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def test_first_load_fills_both_databases(shop, catalog):
    load(shop, catalog(MUG, LAMP, CHAIR))

    assert_loaded(shop, MUG_VALUES, LAMP_VALUES, CHAIR_VALUES)


def test_the_same_code_gets_the_same_id_in_another_shop(new_shop, catalog):
    first, second = new_shop(), new_shop()

    load(first, catalog(MUG, LAMP))
    load(second, catalog("LAMP,Floor lamp,9.99,USD,1", CHAIR, "MUG,Red mug,1.00,EUR,2"))

    first_ids, second_ids = ids_by_name(first), ids_by_name(second)
    assert first_ids["Blue mug"] == second_ids["Red mug"]
    assert first_ids["Desk lamp"] == second_ids["Floor lamp"]
    assert len(set(second_ids.values())) == 3


def test_different_codes_get_different_ids_for_equal_products(shop, catalog):
    load(shop, catalog("MUG-1,Blue mug,12.50,USD,100", "MUG-2,Blue mug,12.50,USD,100"))

    assert_loaded(shop, MUG_VALUES, MUG_VALUES)


def test_without_a_path_the_included_file_is_loaded(shop):
    rows = read_default_file()

    load(shop)

    expected = [
        (row["name"], Decimal(row["price"]), row["currency"], int(row["stock"])) for row in rows
    ]
    assert len(rows) >= 20
    assert_loaded(shop, *expected)


def test_a_rerun_updates_products_and_keeps_stock(shop, catalog):
    load(shop, catalog(MUG, LAMP, CHAIR))
    ids = ids_by_name(shop)
    shop.inventory.run(
        "UPDATE inventory_items SET available_quantity = 90, reserved_quantity = 3, version = 7"
        " WHERE product_id = %s",
        ids["Blue mug"],
    )
    stock_before = stock_rows(shop)

    load(
        shop,
        catalog("MUG,Red mug,13.75,USD,500", "LAMP,Desk lamp,89.90,EUR,0", "PEN,Pen,1.20,USD,40"),
    )

    listed, stock = contents(shop)
    pen = ids_by_name(shop)["Pen"]
    assert listed == {
        ids["Blue mug"]: ("Red mug", Decimal("13.75"), "USD"),
        ids["Desk lamp"]: LAMP_VALUES[:3],
        ids["Oak chair"]: CHAIR_VALUES[:3],
        pen: ("Pen", Decimal("1.20"), "USD"),
    }
    assert stock.pop(pen)[:3] == (40, 0, 0)
    assert stock == stock_before


def test_a_rerun_updates_a_changed_currency(shop, catalog):
    load(shop, catalog(MUG, LAMP))
    stock_before = stock_rows(shop)

    load(shop, catalog("MUG,Blue mug,12.50,EUR,100", LAMP))

    assert_loaded(shop, ("Blue mug", Decimal("12.50"), "EUR", 100), LAMP_VALUES)
    assert stock_rows(shop) == stock_before


def test_an_unchanged_rerun_changes_nothing(shop, catalog):
    path = catalog(MUG, LAMP)
    load(shop, path)
    before = contents(shop)

    load(shop, path)

    assert contents(shop) == before


def test_an_existing_product_without_stock_gets_it_on_the_next_run(shop, catalog):
    path = catalog(MUG, LAMP)
    load(shop, path)
    mug = ids_by_name(shop)["Blue mug"]
    shop.inventory.run("DELETE FROM inventory_items WHERE product_id = %s", mug)
    lamp_stock = stock_rows(shop)

    load(shop, path)

    stock = stock_rows(shop)
    assert stock.pop(mug)[:3] == (100, 0, 0)
    assert stock == lamp_stock
    assert_loaded(shop, MUG_VALUES, LAMP_VALUES)


@pytest.mark.parametrize("stage", ["stock", "products"])
def test_a_killed_run_is_completed_by_the_next_one(shop, catalog, stage):
    path = catalog(MUG, LAMP, CHAIR)
    database, table = {
        "stock": (shop.inventory, "inventory_items"),
        "products": (shop.orders, "products"),
    }[stage]

    with database.connect(autocommit=False) as blocker:
        blocker.execute(f"LOCK TABLE {table} IN SHARE MODE")
        with running_seed(shop, path) as process:
            wait_until(lambda: waits_for_lock(database, table), process)
            assert_nothing_listed_without_stock(shop)
        blocker.rollback()

    for each in (shop.orders, shop.inventory):
        wait_until(lambda: not has_other_connections(each))
    assert_nothing_listed_without_stock(shop)

    load(shop, path)
    assert_loaded(shop, MUG_VALUES, LAMP_VALUES, CHAIR_VALUES)


@pytest.mark.parametrize("stage", ["stock", "products"])
def test_a_run_that_fails_while_saving_is_completed_by_the_next_one(shop, catalog, stage):
    path = catalog(MUG, LAMP, CHAIR)
    database, table = {
        "stock": (shop.inventory, "inventory_items"),
        "products": (shop.orders, "products"),
    }[stage]
    refuse_new_rows_at_commit(database, table)

    result = seed(shop, path)

    assert_clear_error(result)
    assert products(shop) == {}
    stop_refusing(database, table)
    load(shop, path)
    assert_loaded(shop, MUG_VALUES, LAMP_VALUES, CHAIR_VALUES)


@pytest.mark.parametrize(
    "bad_row, reasons",
    [
        pytest.param(",Pen,1.20,USD,7", ["code", "empty"], id="empty-code"),
        pytest.param("  ,Pen,1.20,USD,7", ["code", "empty"], id="code-of-spaces"),
        pytest.param("PEN,,1.20,USD,7", ["name", "empty"], id="empty-name"),
        pytest.param("PEN,  ,1.20,USD,7", ["name", "empty"], id="name-of-spaces"),
        pytest.param("MUG,Pen,1.20,USD,7", ["MUG", "duplicate"], id="duplicate-code"),
        pytest.param("PEN,Pen,-1.20,USD,7", ["price", "negative"], id="negative-price"),
        pytest.param("PEN,Pen,cheap,USD,7", ["price", "number"], id="price-is-text"),
        pytest.param("PEN,Pen,,USD,7", ["price", "number"], id="empty-price"),
        pytest.param('PEN,Pen,"1,20",USD,7', ["price", "number"], id="price-with-comma"),
        pytest.param("PEN,Pen,NaN,USD,7", ["price", "number"], id="price-is-nan"),
        pytest.param("PEN,Pen,Infinity,USD,7", ["price", "number"], id="price-is-infinity"),
        pytest.param("PEN,Pen,1.205,USD,7", ["price", "decimal"], id="price-with-3-decimals"),
        pytest.param("PEN,Pen,1.20,usd,7", ["currency", "capital"], id="lowercase-currency"),
        pytest.param("PEN,Pen,1.20,US,7", ["currency", "capital"], id="2-letter-currency"),
        pytest.param("PEN,Pen,1.20,USDT,7", ["currency", "capital"], id="long-currency"),
        pytest.param("PEN,Pen,1.20,US1,7", ["currency", "capital"], id="digit-in-currency"),
        pytest.param("PEN,Pen,1.20,,7", ["currency", "capital"], id="empty-currency"),
        pytest.param("PEN,Pen,1.20,USD,-7", ["stock", "negative"], id="negative-stock"),
        pytest.param("PEN,Pen,1.20,USD,7.5", ["stock", "whole"], id="fractional-stock"),
        pytest.param("PEN,Pen,1.20,USD,many", ["stock", "whole"], id="stock-is-text"),
        pytest.param("PEN,Pen,1.20,USD,", ["stock", "whole"], id="empty-stock"),
        pytest.param("PEN,Pen,1.20,USD", ["stock"], id="row-too-short"),
        pytest.param(f"PEN,Pen,{TOO_LARGE_PRICE},USD,7", ["price"], id="price-too-large"),
        pytest.param("PE\x00N,Pen,1.20,USD,7", ["code"], id="nul-in-code"),
        pytest.param("PEN,Pe\x00n,1.20,USD,7", ["name"], id="nul-in-name"),
        pytest.param("PEN,Pen,1.2\x000,USD,7", ["price"], id="nul-in-price"),
        pytest.param("PEN,Pen,1.20,US\x00D,7", ["currency"], id="nul-in-currency"),
        pytest.param("PEN,Pen,1.20,USD,7\x00", ["stock"], id="nul-in-stock"),
    ],
)
def test_a_bad_row_is_refused_and_nothing_is_written(shop, catalog, bad_row, reasons):
    path = catalog(MUG, LAMP, bad_row, CHAIR)

    result = seed(shop, path)

    assert_refused(result, path, 4, reasons)
    assert contents(shop) == ({}, {})


def test_stock_above_the_database_limit_is_refused(shop, catalog):
    path = catalog(MUG, LAMP, "PEN,Pen,1.20,USD,2147483648", CHAIR)

    result = seed(shop, path)

    assert_refused(result, path, 4, ["stock", "2147483647"])
    assert contents(shop) == ({}, {})


def test_the_largest_price_that_fits_is_loaded_exactly(shop, catalog):
    load(shop, catalog(MUG, f"YACHT,Yacht,{LARGEST_PRICE},USD,1"))

    assert_loaded(shop, MUG_VALUES, ("Yacht", Decimal(LARGEST_PRICE), "USD", 1))


@pytest.mark.parametrize(
    "bad_row",
    [
        pytest.param(f"PEN,Pen,{TOO_LARGE_PRICE},USD,70", id="price-too-large"),
        pytest.param("PEN,Pe\x00n,1.20,USD,70", id="nul-in-name"),
    ],
)
def test_a_corrected_file_loads_its_own_stock_after_a_refused_one(shop, catalog, bad_row):
    refused = seed(shop, catalog("MUG,Blue mug,12.50,USD,999", bad_row))
    assert_clear_error(refused)

    load(shop, catalog(MUG, "PEN,Pen,1.20,USD,7"))

    assert_loaded(shop, MUG_VALUES, ("Pen", Decimal("1.20"), "USD", 7))


@pytest.mark.parametrize("missing", HEADER.split(","))
def test_a_missing_column_is_refused_and_nothing_is_written(shop, catalog, missing):
    columns = HEADER.split(",")
    position = columns.index(missing)

    def without_column(line):
        cells = line.split(",")
        return ",".join(cells[:position] + cells[position + 1 :])

    path = catalog(without_column(MUG), without_column(LAMP), header=without_column(HEADER))

    result = seed(shop, path)

    assert_refused(result, path, 1, [missing, "missing"])
    assert contents(shop) == ({}, {})


@pytest.mark.parametrize("spaces", ["", " "], ids=["exact", "with-spaces"])
@pytest.mark.parametrize("repeated", HEADER.split(","))
def test_a_repeated_column_is_refused_and_nothing_is_written(shop, catalog, repeated, spaces):
    position = HEADER.split(",").index(repeated)

    def with_repeated_column(line):
        return f"{line},{spaces}{line.split(',')[position]}{spaces}"

    path = catalog(
        with_repeated_column(MUG), with_repeated_column(LAMP), header=with_repeated_column(HEADER)
    )

    result = seed(shop, path)

    assert_refused(result, path, 1, [repeated])
    assert contents(shop) == ({}, {})


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([MUG, LAMP, UNCLOSED_QUOTE, CHAIR], id="unclosed"),
        pytest.param([MUG, LAMP, 'PEN,Pen,1.20,USD,"7'], id="unclosed-in-the-last-cell"),
        pytest.param(
            [MUG, LAMP, UNCLOSED_QUOTE, CHAIR, 'SHELF,"Shelf, wide",20.00,USD,1'],
            id="unclosed-before-a-quoted-row",
        ),
        pytest.param([MUG, TWO_LINE_NAME, UNCLOSED_QUOTE, CHAIR], id="unclosed-after-line-break"),
        pytest.param([MUG, "", UNCLOSED_QUOTE, CHAIR], id="unclosed-after-blank-line"),
        pytest.param([MUG, LAMP, TEXT_AFTER_QUOTE, CHAIR], id="text-after-quote"),
        pytest.param(
            [MUG, TWO_LINE_NAME, TEXT_AFTER_QUOTE, CHAIR], id="text-after-quote-after-line-break"
        ),
    ],
)
def test_broken_quotes_are_refused_with_the_row_where_they_start(shop, catalog, rows):
    path = catalog(*rows)

    result = seed(shop, path)

    assert_refused(result, path, 4, ["quote"])
    assert contents(shop) == ({}, {})


def test_broken_quotes_in_the_header_are_refused(shop, catalog):
    path = catalog(MUG, LAMP, header='code,name,price,currency,"stock')

    result = seed(shop, path)

    assert_refused(result, path, 1, ["quote"])
    assert contents(shop) == ({}, {})


def test_a_file_with_semicolons_is_refused_with_advice_to_use_commas(shop, catalog):
    path = catalog(
        "MUG;Blue mug;12,50;USD;100",
        'SHELF;"Shelf; wide";20,00;USD;1',
        header=HEADER.replace(",", ";"),
        encoding="utf-8-sig",
        newline="\r\n",
    )

    result = seed(shop, path)

    assert_clear_error(result)
    message = result.stderr.replace(str(path), "").lower()
    assert "comma" in message
    assert "missing" not in message
    assert contents(shop) == ({}, {})


@pytest.mark.parametrize(
    "blank_lines",
    [
        pytest.param([""], id="one"),
        pytest.param(["", "", ""], id="several"),
        pytest.param(["   "], id="only-spaces"),
    ],
)
def test_blank_lines_above_a_semicolon_header_keep_the_advice(shop, catalog, blank_lines):
    path = catalog(
        *blank_lines[1:], HEADER.replace(",", ";"), "A;Mug;12,50;EUR;5", header=blank_lines[0]
    )

    result = seed(shop, path)

    assert_clear_error(result)
    message = result.stderr.replace(str(path), "").lower()
    assert "comma" in message
    assert "missing" not in message
    assert contents(shop) == ({}, {})


def test_a_semicolon_in_a_name_is_kept(shop, catalog):
    load(shop, catalog(MUG, "SET,Cup; saucer; spoon,15.00,USD,6"))

    assert_loaded(shop, MUG_VALUES, ("Cup; saucer; spoon", Decimal("15.00"), "USD", 6))


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([MUG, ",,,,", LAMP], id="commas-in-the-middle"),
        pytest.param([MUG, LAMP, ",,,,", ",,,,"], id="commas-at-the-end"),
        pytest.param([MUG, " , ,  ,, ", LAMP], id="commas-and-spaces-in-the-middle"),
        pytest.param([MUG, LAMP, " , ,  ,, "], id="commas-and-spaces-at-the-end"),
        pytest.param([MUG, LAMP, ",,,,,,,"], id="more-commas-than-columns"),
    ],
)
def test_a_row_with_only_empty_cells_is_skipped(shop, catalog, rows):
    load(shop, catalog(*rows))

    assert_loaded(shop, MUG_VALUES, LAMP_VALUES)


def test_a_bad_row_after_empty_rows_keeps_its_row_number(shop, catalog):
    path = catalog(MUG, ",,,,", "", " , ,  ,, ", "PEN,Pen,-1.20,USD,7", CHAIR)

    result = seed(shop, path)

    assert_refused(result, path, 6, ["price", "negative"])
    assert contents(shop) == ({}, {})


def assert_refused(result, path, row, reasons):
    assert_clear_error(result)
    message = result.stderr.replace(str(path), "")
    assert re.search(rf"\b{row}\b", message), f"row {row} is not named in: {message}"
    for reason in reasons:
        assert reason.lower() in message.lower()


def test_a_bad_file_changes_nothing_in_a_filled_shop(shop, catalog):
    load(shop, catalog(MUG, LAMP))
    before = contents(shop)

    result = seed(shop, catalog("MUG,Red mug,1.00,USD,5", CHAIR, "LAMP,Lamp,-1.00,EUR,5"))

    assert_clear_error(result)
    assert contents(shop) == before


def test_a_missing_file_is_an_error(shop, tmp_path):
    path = tmp_path / "nowhere.csv"

    result = seed(shop, path)

    assert_clear_error(result)
    assert path.name in result.stderr
    assert contents(shop) == ({}, {})


def test_an_empty_file_is_an_error(shop, tmp_path):
    path = tmp_path / "empty.csv"
    path.touch()

    result = seed(shop, path)

    assert_clear_error(result)
    assert contents(shop) == ({}, {})


def test_a_file_with_only_a_header_is_refused(shop, catalog):
    result = seed(shop, catalog())

    assert_clear_error(result)
    assert "no products" in result.stderr.lower()
    assert contents(shop) == ({}, {})


def test_a_file_with_only_a_header_and_empty_rows_is_refused(shop, catalog):
    result = seed(shop, catalog(",,,,", " , ,  ,, "))

    assert_clear_error(result)
    assert "no products" in result.stderr.lower()
    assert contents(shop) == ({}, {})


def test_a_file_that_is_not_utf_8_is_refused(shop, catalog):
    result = seed(shop, catalog(MUG, "GLASS,Çay bardağı,3.50,TRY,3", encoding="cp1254"))

    assert_clear_error(result)
    assert "UTF-8" in result.stderr
    assert contents(shop) == ({}, {})


@pytest.mark.parametrize("problem", ["nothing listens", "no answer", "wrong password"])
@pytest.mark.parametrize("prefix", ["POSTGRES_", "INVENTORY_POSTGRES_"])
def test_an_unreachable_database_is_an_error(shop, catalog, prefix, problem):
    path = catalog(MUG, LAMP)
    database = shop.orders if prefix == "POSTGRES_" else shop.inventory
    with socket.create_server((database.host, 0)) as silent:
        port = {
            "nothing listens": free_port(),
            "no answer": silent.getsockname()[1],
            "wrong password": database.port,
        }[problem]
        password = "wrong-secret" if problem == "wrong password" else database.password
        changed = {f"{prefix}PORT": str(port), f"{prefix}PASSWORD": password}

        result = seed(shop, path, **changed)

    assert_clear_error(result)
    assert str(port) in result.stderr or database.name in result.stderr
    output = result.stdout + result.stderr
    for secret in (password, shop.orders.password, shop.inventory.password):
        assert secret not in output
    assert products(shop) == {}


def test_names_keep_commas_quotes_and_other_letters(shop, catalog):
    load(
        shop,
        catalog(
            'SHELF,"Shelf, wide",20.00,USD,1',
            'SCREEN,"Screen 27"" ""Pro""",300.00,USD,2',
            "GLASS,Çay bardağı ışıltılı,3.50,TRY,3",
            "TEA,抹茶,8.00,JPY,4",
        ),
    )

    assert_loaded(
        shop,
        ("Shelf, wide", Decimal("20.00"), "USD", 1),
        ('Screen 27" "Pro"', Decimal("300.00"), "USD", 2),
        ("Çay bardağı ışıltılı", Decimal("3.50"), "TRY", 3),
        ("抹茶", Decimal("8.00"), "JPY", 4),
    )


def test_a_file_saved_by_excel_works(shop, catalog):
    load(shop, catalog(MUG, "GLASS,Çay bardağı,3.50,TRY,3", encoding="utf-8-sig", newline="\r\n"))

    assert_loaded(shop, MUG_VALUES, ("Çay bardağı", Decimal("3.50"), "TRY", 3))


def test_price_zero_and_stock_zero_are_allowed(shop, catalog):
    load(shop, catalog("GIFT,Sticker,0,USD,10", "SOON,Teapot,30.00,USD,0"))

    assert_loaded(
        shop,
        ("Sticker", Decimal("0.00"), "USD", 10),
        ("Teapot", Decimal("30.00"), "USD", 0),
    )


def database_with(shop, table):
    return {"inventory_items": shop.inventory, "products": shop.orders}[table]


def hide_table(shop, table):
    database_with(shop, table).run(f"ALTER TABLE {table} RENAME TO hidden_{table}")


def show_table(shop, table):
    database_with(shop, table).run(f"ALTER TABLE hidden_{table} RENAME TO {table}")


def connection_counter(database):
    server = replace(database, name="postgres")

    def open_connections():
        [(count,)] = server.rows(
            "SELECT count(*) FROM pg_stat_activity"
            " WHERE datname = %s AND backend_type = 'client backend'",
            database.name,
        )
        return count

    def finished_connections():
        [(count,)] = server.rows(
            "SELECT sessions FROM pg_stat_database WHERE datname = %s", database.name
        )
        return count

    wait_until(lambda: open_connections() == 0)
    before = finished_connections()
    return lambda: open_connections() + finished_connections() - before


def timed_seed(shop, *args):
    call = script_call(shop, *args)
    start = time.monotonic()
    result = subprocess.run(**call, capture_output=True, timeout=120)
    return result, time.monotonic() - start


@pytest.mark.parametrize(
    "table, other_table", [("inventory_items", "products"), ("products", "inventory_items")]
)
def test_a_table_that_appears_late_is_waited_for(shop, catalog, table, other_table):
    hide_table(shop, table)
    connections = connection_counter(database_with(shop, table))

    with running_seed(shop, catalog(MUG, LAMP, CHAIR)) as process:
        wait_until(connections, process)
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=5)
            pytest.fail(f"the script did not wait for {table}: {process.stderr.read()}")
        assert database_with(shop, other_table).rows(f"SELECT * FROM {other_table}") == []
        show_table(shop, table)
        _, errors = process.communicate(timeout=30)

    assert process.returncode == 0, errors
    assert_loaded(shop, MUG_VALUES, LAMP_VALUES, CHAIR_VALUES)


def test_a_table_that_never_appears_stops_the_load_at_the_wait_limit(new_shop, catalog):
    limit = 5
    path = catalog(MUG, LAMP, CHAIR)
    shops = {"inventory_items": new_shop(), "products": new_shop()}
    for table, shop in shops.items():
        hide_table(shop, table)

    with ThreadPoolExecutor() as pool:
        runs = list(pool.map(lambda shop: timed_seed(shop, path, "--wait", limit), shops.values()))

    for (table, shop), (result, seconds) in zip(shops.items(), runs):
        show_table(shop, table)
        ended = f"{table}: ended after {seconds:.1f} s: {result.stderr}"
        assert limit <= seconds <= limit + 15, ended
        assert_clear_error(result)
        assert re.search(rf"\btable\b.*\b{table}\b|\b{table}\b.*\btable\b", result.stderr)
        assert contents(shop) == ({}, {})


def test_the_help_says_that_the_wait_limit_is_60_seconds_by_default():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, timeout=30
    )

    assert result.returncode == 0, result.stderr
    wait_help = " ".join(result.stdout.partition("--wait SECONDS")[2].split())
    assert re.search(r"\bdefault: 60\b", wait_help), result.stdout


def test_a_bad_file_is_refused_without_waiting_for_tables(shop, catalog):
    hide_table(shop, "inventory_items")
    hide_table(shop, "products")
    path = catalog(MUG, "PEN,Pen,-1.20,USD,7")

    result, seconds = timed_seed(shop, path)

    assert_refused(result, path, 3, ["price", "negative"])
    assert seconds < 20
    show_table(shop, "inventory_items")
    show_table(shop, "products")
    assert contents(shop) == ({}, {})


def test_the_script_contains_no_shop_data():
    assert SCRIPT.is_file(), f"{SCRIPT} does not exist"
    source = SCRIPT.read_text(encoding="utf-8")
    values = {row[column] for row in read_default_file() for column in HEADER.split(",")[:4]}

    found = {value for value in values if re.search(rf"(?<!\w){re.escape(value)}(?!\w)", source)}

    assert found == set()
