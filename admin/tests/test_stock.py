from conftest import alerts, columns, expect_nothing_ran, read_rows, rows
from playwright.sync_api import expect


def database_stock(stack):
    stock = {
        product: (available, reserved)
        for product, available, reserved in stack.rows(
            "inventory-postgres",
            "SELECT product_id::text, available_quantity, reserved_quantity FROM inventory_items",
        )
    }
    return [
        {"id": product, "name": name, "available": numbers[0], "reserved": numbers[1]}
        for product, name in stack.rows("postgres", "SELECT id::text, name FROM products")
        for numbers in [stock.get(product, (None, None))]
    ]


def sorted_by_name(names):
    return names in (sorted(names), sorted(names, key=str.casefold))


def test_stock_equals_both_databases(stack, filled_shop, admin):
    shown = admin.json("/api/stock")["products"]
    expected = database_stock(stack)
    assert len(expected) > 100
    assert sorted(shown, key=lambda p: p["id"]) == sorted(expected, key=lambda p: p["id"])
    assert filled_shop.stock_without_product not in {product["id"] for product in shown}
    assert sorted_by_name([product["name"] for product in shown])


def test_no_stock_record_is_not_zero(filled_shop, admin):
    products = {product["id"]: product for product in admin.json("/api/stock")["products"]}
    numbers = {
        key: (products[product]["available"], products[product]["reserved"])
        for key, product in filled_shop.products.items()
    }
    assert numbers["mug"][1] >= 3
    assert numbers["sold out"] == (0, 5)
    assert numbers["no record"] == (None, None)


def test_stock_page_shows_every_product(stack, filled_shop, page):
    expected = database_stock(stack)
    page.goto("/stock")
    shown = read_rows(page, len(expected))
    assert columns(page) == ["Product", "Available", "Reserved"]
    assert sorted_by_name([row[0] for row in shown])
    without_record = [row for row in shown if "No stock record" in " ".join(row[1:])]
    missing = [product["name"] for product in expected if product["available"] is None]
    assert sorted(row[0] for row in without_record) == sorted(missing)
    assert not any(character.isdigit() for row in without_record for character in "".join(row[1:]))
    assert sorted(row for row in shown if row not in without_record) == sorted(
        [product["name"], str(product["available"]), str(product["reserved"])]
        for product in expected
        if product["available"] is not None
    )
    expect(alerts(page)).to_have_count(0)


def test_html_in_a_product_name_is_text_on_the_stock_page(filled_shop, page):
    page.goto("/stock")
    for key in ("image", "script"):
        row = rows(page).filter(has_text=filled_shop.names[key])
        expect(row).to_have_count(1)
        expect(row).to_be_visible()
    expect_nothing_ran(page)


def test_html_in_a_product_name_is_text_on_the_order_page(filled_shop, page):
    page.goto(f"/orders/{filled_shop.orders['many items'].id}")
    for key in ("image", "script"):
        expect(rows(page).filter(has_text=filled_shop.names[key])).to_have_count(1)
    expect_nothing_ran(page)
