import json
import os
import re
import time
import uuid
from collections import defaultdict
from decimal import Decimal

import pytest
from playwright.sync_api import expect, sync_playwright

START = 1_800_000_000


def product(name, price, currency="USD"):
    return {"id": str(uuid.uuid4()), "name": name, "price": price, "currency": currency}


class FakeShop:
    """Answers the page's API calls like order-service does, and records them.

    A fault is "down" (no connection), "lost" (the request is carried out, but the answer never
    arrives), "bad_gateway" (nginx without order-service), "stock_refused" (the order was
    cancelled before the submit) or a refusal like (404, "product_not_found").

    Accounts are kept by email. `logged_in` is the email of the session, or None for a guest.
    """

    def __init__(self, page):
        self.page = page
        self.products = [
            product("Coffee mug", "12.50"),
            product("Eraser", "0.10"),
            product("Notebook", "7.95"),
            product("Paris map", "5.00", "EUR"),
        ]
        self.orders = {}
        self.accounts = {}
        self.owners = {}
        self.logged_in = None
        self.calls = []
        self.held = []
        self.held_action = None
        self.faults = defaultdict(list)
        self.permanent_faults = {}
        self.state = ("PENDING", "NOT_STARTED")
        self.unanswered = 0
        page.on("request", lambda request: self.track(request, 1))
        page.on("requestfinished", lambda request: self.track(request, -1))
        page.on("requestfailed", lambda request: self.track(request, -1))
        page.route("**/api/**", self.answer)

    def track(self, request, change):
        if "/api/" in request.url:
            self.unanswered += change

    def fail(self, action, *faults):
        self.faults[action] += faults

    def always_fail(self, action, fault):
        self.permanent_faults[action] = fault

    def report(self, status, payment_status):
        self.state = (status, payment_status)
        for order in self.orders.values():
            if order["submitted"]:
                order["status"], order["paymentStatus"] = self.state

    def hold(self, action):
        self.held_action = action

    def release(self):
        self.held_action = None
        while self.held:
            self.held.pop(0)()

    def add_account(self, email, password="violet kettle on the roof"):
        self.accounts[email] = {"id": str(uuid.uuid4()), "password": password}

    def submitted_order(self, name="Coffee mug", quantity=2, owner=None):
        order = self.new_order(str(uuid.uuid4()), "USD", owner)
        self.add_item(order, self.id_of(name), quantity)
        order["submitted"] = True
        order["status"], order["paymentStatus"] = self.state
        return order["id"]

    def id_of(self, name):
        return next(item["id"] for item in self.products if item["name"] == name)

    def count(self, action):
        return len(self.called(action))

    def called(self, action):
        return [call for call in self.calls if call["action"] == action]

    def writes(self):
        return [call for call in self.calls if call["action"] in ("create", "add", "submit")]

    def settle(self):
        self.page.wait_for_timeout(20)
        deadline = time.monotonic() + 5
        while self.unanswered:
            assert time.monotonic() < deadline, "an API call was never answered"
            self.page.wait_for_timeout(5)
        self.page.evaluate("() => 0")

    def advance(self, seconds):
        self.settle()
        for _ in range(int(seconds * 2)):
            self.page.clock.run_for(500)
            self.settle()

    def advance_until_visible(self, locator, seconds):
        self.settle()
        for _ in range(int(seconds * 2)):
            if locator.is_visible():
                return
            self.advance(0.5)
        expect(locator).to_be_visible()

    def answer(self, route):
        method = route.request.method
        path = re.sub(r"^[a-z]+://[^/]+|\?.*$", "", route.request.url)
        action, order_id = self.recognize(method, path)
        body = json.loads(route.request.post_data or "null")
        self.calls.append({"action": action, "order": order_id, "body": body})
        fault = self.faults[action].pop(0) if self.faults[action] else None
        fault = fault or self.permanent_faults.get(action)

        def reply():
            self.reply(route, action, order_id, body, fault)

        if action == self.held_action:
            self.held.append(reply)
        else:
            reply()

    def recognize(self, method, path):
        if (method, path) == ("GET", "/api/products"):
            return "products", None
        accounts = {
            ("POST", "/api/accounts"): "sign_up",
            ("GET", "/api/session"): "session",
            ("POST", "/api/session"): "log_in",
            ("DELETE", "/api/session"): "log_out",
            ("GET", "/api/orders"): "list",
        }
        if action := accounts.get((method, path)):
            return action, None
        if (method, path) == ("POST", "/api/orders"):
            return "create", None
        if match := re.fullmatch(r"/api/orders/([^/]+)(/items|/submit)?", path):
            actions = {("GET", None): "get", ("POST", "/items"): "add", ("POST", "/submit"): "submit"}
            if action := actions.get((method, match[2])):
                return action, match[1]
        return f"unknown {method} {path}", None

    def reply(self, route, action, order_id, body, fault):
        if fault == "down":
            route.abort("connectionrefused")
        elif fault == "bad_gateway":
            html = "<html><h1>502 Bad Gateway</h1></html>"
            route.fulfill(status=502, content_type="text/html", body=html)
        elif fault == "lost":
            self.handle(action, order_id, body)
            route.abort("connectionreset")
        else:
            if fault == "stock_refused":
                self.orders[order_id]["status"] = "CANCELLED"
                fault = (409, "order_not_modifiable")
            status, answer = fault or self.handle(action, order_id, body)
            if isinstance(answer, str):
                answer = {"status": status, "error": answer, "message": "Refused by the fake shop"}
            if status == 204:
                route.fulfill(status=status)
                return
            route.fulfill(
                status=status,
                content_type="application/json",
                body=json.dumps(answer, default=float),
            )

    def new_order(self, customer_id, currency, owner=None):
        order = {
            "id": str(uuid.uuid4()),
            "customerId": self.accounts[owner]["id"] if owner else customer_id,
            "status": "PENDING",
            "paymentStatus": "NOT_STARTED",
            "submitted": False,
            "totalAmount": Decimal(0),
            "currency": currency,
            "createdAt": "2026-01-01T10:00:00Z",
            "updatedAt": "2026-01-01T10:00:00Z",
            "items": [],
        }
        self.orders[order["id"]] = order
        self.owners[order["id"]] = owner
        return order

    def add_item(self, order, product_id, quantity):
        price = next(Decimal(item["price"]) for item in self.products if item["id"] == product_id)
        order["items"].append(
            {
                "id": str(uuid.uuid4()),
                "productId": product_id,
                "quantity": quantity,
                "unitPrice": price,
                "subtotal": price * quantity,
            }
        )
        order["totalAmount"] += price * quantity

    def handle(self, action, order_id, body):
        if action == "products":
            return 200, [{**item, "price": Decimal(item["price"])} for item in self.products]
        if action == "create":
            try:
                uuid.UUID(body["customerId"])
                currency = body["currency"]
            except (KeyError, TypeError, ValueError, AttributeError):
                return 400, "validation_error"
            return 201, self.new_order(body["customerId"], currency, self.logged_in)
        if action in ("sign_up", "session", "log_in", "log_out", "list"):
            return self.handle_account(action, body)
        order = self.orders.get(order_id)
        if order is None or self.owners[order_id] not in (None, self.logged_in):
            return 404, "not_found"
        if action == "add":
            return self.handle_add(order, body)
        if action == "submit":
            return self.handle_submit(order)
        return 200, order

    def handle_account(self, action, body):
        if action == "sign_up":
            if "@" not in body["email"] or not 15 <= len(body["password"]) <= 128:
                return 400, "validation_error"
            if body["email"] in self.accounts:
                return 409, "email_taken"
            self.add_account(body["email"], body["password"])
            return 201, {"email": body["email"]}
        if action == "log_in":
            account = self.accounts.get(body["email"])
            if account is None or account["password"] != body["password"]:
                return 401, "login_failed"
            self.logged_in = body["email"]
        if action == "log_out":
            self.logged_in = None
            return 204, None
        if action == "list":
            if self.logged_in is None:
                return 401, "not_logged_in"
            own = [order for order in self.orders.values() if self.is_listed(order)]
            return 200, own[::-1]
        return 200, {"email": self.logged_in}

    def is_listed(self, order):
        return order["submitted"] and self.owners[order["id"]] == self.logged_in

    def handle_add(self, order, body):
        if type(body.get("quantity")) is not int or body["quantity"] < 1:
            return 400, "validation_error"
        if order["submitted"] or order["status"] != "PENDING":
            return 409, "order_not_modifiable"
        found = [item for item in self.products if item["id"] == body.get("productId")]
        if not found:
            return 404, "product_not_found"
        if found[0]["currency"] != order["currency"]:
            return 409, "currency_mismatch"
        self.add_item(order, body["productId"], body["quantity"])
        return 200, order

    def handle_submit(self, order):
        if not order["submitted"]:
            if order["status"] != "PENDING":
                return 409, "order_not_modifiable"
            if not order["items"]:
                return 409, "order_empty"
            order["submitted"] = True
            order["status"], order["paymentStatus"] = self.state
        return 200, order


@pytest.fixture(scope="session")
def storefront_url():
    url = os.environ.get("STOREFRONT_URL")
    if not url:
        pytest.exit("Set STOREFRONT_URL, for example http://127.0.0.1:3000", returncode=2)
    return url.rstrip("/")


@pytest.fixture(scope="session")
def browser():
    expect.set_options(timeout=5_000)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        yield browser
        browser.close()


@pytest.fixture
def page(browser, storefront_url):
    context = browser.new_context(base_url=storefront_url)
    context.set_default_timeout(5_000)
    yield context.new_page()
    context.close()


@pytest.fixture
def shop(page):
    return FakeShop(page)


@pytest.fixture
def stopped_clock(page):
    page.clock.install(time=START)
    page.clock.pause_at(START + 1)
