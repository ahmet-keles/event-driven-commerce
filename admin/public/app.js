const FAILURES = {
  order_database_unavailable: "The order database is not answering",
  inventory_database_unavailable: "The inventory database is not answering",
  kafka_unavailable: "Kafka is not answering",
};
const NO_ANSWER = "The admin page is not answering. Check that it is running, then refresh.";
const BROKEN = "This could not be loaded. The reason is in the log: docker compose logs admin";
const ORDER_COLUMNS = ["Time", "Order", "Status", "Payment status", "Total"];
const SEND = "uv run python scripts/dead_letters.py send";

const PAGES = {
  "/": { title: "Orders", load: () => orderList("submitted", "No orders yet") },
  "/not-submitted": {
    title: "Not submitted",
    load: () => orderList("not-submitted", "No unfinished orders"),
  },
  "/stock": { title: "Stock", load: stock },
  "/dead-letters": { title: "Dead letters", load: deadLetters },
};

const element = (id) => document.getElementById(id);
let busy = false;

class Refused extends Error {
  constructor(status, code) {
    super(code);
    this.status = status;
    this.code = code;
  }
}

async function read(path) {
  const response = await fetch(`/api${path}`, { signal: AbortSignal.timeout(45_000) });
  if (response.ok) return response.json();
  const { error } = await response.json().catch(() => ({}));
  throw new Refused(response.status, error);
}

function reason(error) {
  if (!(error instanceof Refused)) return NO_ANSWER;
  return FAILURES[error.code] ? `${FAILURES[error.code]}. Refresh to try again.` : BROKEN;
}

function node(tag, properties, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children);
  return made;
}

const paragraph = (text) => node("p", {}, text);
const time = (createdAt) => `${createdAt.slice(0, 19).replace("T", " ")} UTC`;
const money = (amount, currency) => `${amount} ${currency}`;
const numberCell = (text) => node("td", { className: "number" }, String(text));
const orderLink = (id) => node("a", { href: `/orders/${id}` }, id);

function table(columns, numbers, rows) {
  const heads = columns.map((name) =>
    node("th", { scope: "col", className: numbers.includes(name) ? "number" : "" }, name),
  );
  const body = node("tbody", {}, ...rows);
  const whole = node("table", {}, node("thead", {}, node("tr", {}, ...heads)), body);
  return { body, block: node("div", { className: "wide" }, whole) };
}

function factList(facts) {
  const rows = Object.entries(facts).map(([name, value]) =>
    node("div", {}, node("dt", {}, name), node("dd", {}, value)),
  );
  return node("dl", {}, ...rows);
}

function orderRow(order) {
  return node(
    "tr",
    {},
    node("td", {}, time(order.createdAt)),
    node("td", {}, orderLink(order.id)),
    node("td", {}, order.status),
    node("td", {}, order.paymentStatus),
    numberCell(money(order.totalAmount, order.currency)),
  );
}

async function orderList(list, empty) {
  let { orders, next } = await read(`/orders?list=${list}`);
  if (orders.length === 0) return [paragraph(empty)];
  const { body, block } = table(ORDER_COLUMNS, ["Total"], orders.map(orderRow));
  const older = node("button", { type: "button", hidden: next === null }, "Show older");
  older.addEventListener("click", () =>
    run(async () => {
      const query = new URLSearchParams({ list, before: next });
      ({ orders, next } = await read(`/orders?${query}`));
      body.append(...orders.map(orderRow));
      older.hidden = next === null;
    }),
  );
  return [block, older];
}

async function oneOrder() {
  let order;
  try {
    order = await read(location.pathname);
  } catch (error) {
    if (error.code === "order_not_found") return [paragraph("Order not found")];
    throw error;
  }
  const price = (amount) => money(amount, order.currency);
  const rows = order.items.map((item) =>
    node(
      "tr",
      {},
      node("td", {}, item.name ?? `Unknown product ${item.productId}`),
      numberCell(item.quantity),
      numberCell(price(item.unitPrice)),
      numberCell(price(item.subtotal)),
    ),
  );
  const facts = factList({
    Status: order.status,
    "Payment status": order.paymentStatus,
    Time: time(order.createdAt),
    Total: price(order.totalAmount),
  });
  if (rows.length === 0) return [facts, paragraph("This order has no items.")];
  const numbers = ["Quantity", "Unit price", "Subtotal"];
  return [facts, table(["Product", ...numbers], numbers, rows).block];
}

async function stock() {
  const { products } = await read("/stock");
  if (products.length === 0) {
    return [
      paragraph("No products yet. Load them with this command, then refresh:"),
      node("pre", {}, node("code", {}, "docker compose run --rm load-products")),
    ];
  }
  const rows = products.map(({ name, available, reserved }) => {
    const numbers =
      available === null
        ? [node("td", { className: "number quiet", colSpan: 2 }, "No stock record")]
        : [numberCell(available), numberCell(reserved)];
    return node("tr", {}, node("td", {}, name), ...numbers);
  });
  return [table(["Product", "Available", "Reserved"], ["Available", "Reserved"], rows).block];
}

function deadLetter(message) {
  return node(
    "li",
    {},
    node("h2", {}, message.id),
    factList({
      Event: message.event,
      Order: message.orderExists ? orderLink(message.order) : message.order,
      Failed: message.failed,
      Service: message.service,
      Reason: message.reason,
    }),
    paragraph("To send it back, run this in the project folder:"),
    node("pre", {}, node("code", {}, `${SEND} ${message.id}`)),
  );
}

async function deadLetters() {
  const { messages } = await read("/dead-letters");
  if (messages.length === 0) return [paragraph("No messages are waiting.")];
  const list = node("ul", { role: "list" }, ...messages.map(deadLetter));
  if (messages[0].orderExists !== null) return [list];
  const text = `${FAILURES.order_database_unavailable}, so no order has a link here.`;
  return [node("p", { role: "alert" }, text), list];
}

async function run(task) {
  if (busy) return;
  busy = true;
  element("refresh").setAttribute("aria-disabled", "true");
  element("alert").textContent = "";
  element("loading").textContent = "Loading";
  try {
    await task();
  } catch (error) {
    console.error(error);
    element("alert").textContent = reason(error);
  }
  element("loading").textContent = "";
  element("refresh").setAttribute("aria-disabled", "false");
  busy = false;
}

function orderTitle() {
  const id = location.pathname.replace("/orders/", "");
  try {
    return `Order ${decodeURIComponent(id)}`;
  } catch {
    return `Order ${id}`;
  }
}

const page = PAGES[location.pathname] ?? { title: orderTitle(), load: oneOrder };

function load() {
  return run(async () => {
    let parts = [];
    try {
      parts = await page.load();
    } finally {
      element("content").replaceChildren(...parts);
    }
  });
}

document.title = `${page.title} - Shop admin`;
element("title").textContent = page.title;
for (const link of document.querySelectorAll("nav a")) {
  if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
}
element("refresh").addEventListener("click", load);
load();
