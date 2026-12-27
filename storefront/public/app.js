const ENDS = {
  "CONFIRMED COMPLETED": "Paid",
  "CONFIRMED NOT_REQUIRED": "Paid: free order",
  "CANCELLED FAILED": "Cancelled: payment declined",
  "CANCELLED NOT_STARTED": "Cancelled: out of stock",
};
const NO_ANSWER = "The shop is not answering.";

const element = (id) => document.getElementById(id);
const sleep = (milliseconds) => new Promise((done) => setTimeout(done, milliseconds));
const fromTemplate = (id) => element(id).content.cloneNode(true);

const orderInAddress = () => new URLSearchParams(location.search).get("order");

const chosen = new Map();
let shownOrder = orderInAddress();
let unsubmittedOrder = null;

class Refused extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function call(method, path, body) {
  for (let attempt = 1; ; attempt++) {
    const response = await fetch(`/api${path}`, {
      method,
      headers: body && { "Content-Type": "application/json" },
      body: body && JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
    if (response.ok) return response.json();
    const { error, message } = await response.json().catch(() => ({}));
    if (error !== "concurrent_modification" || attempt === 5) {
      throw new Refused(response.status, error, message);
    }
    await sleep(200 * attempt);
  }
}

function show(target, text) {
  if (target.textContent !== text) target.textContent = text;
}

function reason(error) {
  if (!(error.status >= 400 && error.status < 500)) return NO_ANSWER;
  if (!error.message) return "The shop refused this.";
  return `The shop refused this: ${error.message.replace(/\.?$/, ".")}`;
}

function toCents(price) {
  return BigInt(Math.round(price * 100));
}

function money(cents, currency) {
  const digits = String(cents).padStart(3, "0");
  return `${digits.slice(0, -2)}.${digits.slice(-2)} ${currency}`;
}

function lock(locked) {
  for (const fieldset of document.querySelectorAll("fieldset")) fieldset.disabled = locked;
}

function isWhole(quantity) {
  return Number.isInteger(quantity) && quantity >= 1;
}

function updateOrder() {
  const rows = [...chosen.values()];
  let total = 0n;
  let wrong = false;
  for (const { product, input, hint } of rows) {
    const quantity = Number(input.value);
    const whole = isWhole(quantity);
    input.setAttribute("aria-invalid", String(!whole));
    show(hint, whole ? "" : "Enter a whole number of 1 or more");
    if (whole) total += toCents(product.price) * BigInt(quantity);
    else wrong = true;
  }
  element("nothing-chosen").hidden = rows.length > 0;
  show(element("jump"), `Your order (${rows.length})`);
  if (rows.length === 0) show(element("total"), "");
  else if (wrong) show(element("total"), "Total: –");
  else show(element("total"), `Total: ${money(total, rows[0].product.currency)}`);
  element("submit").disabled = wrong || rows.length === 0;
}

function add(product) {
  show(element("alert"), "");
  const [first] = chosen.values();
  if (first && first.product.currency !== product.currency) {
    show(
      element("alert"),
      `This order is in ${first.product.currency}. ${product.name} is in ${product.currency}, so it needs its own order.`,
    );
    return;
  }
  const row = chosen.get(product.id);
  if (row) {
    const quantity = Number(row.input.value);
    row.input.value = isWhole(quantity) ? quantity + 1 : 1;
  } else {
    choose(product);
  }
  updateOrder();
}

function choose(product) {
  const item = fromTemplate("chosen-row").firstElementChild;
  const input = item.querySelector("input");
  const remove = item.querySelector("button");
  const hint = item.querySelector(".hint");
  hint.id = `hint-${product.id}`;
  item.querySelector(".name").textContent = product.name;
  input.setAttribute("aria-label", `Quantity of ${product.name}`);
  input.setAttribute("aria-describedby", hint.id);
  input.addEventListener("input", updateOrder);
  remove.setAttribute("aria-label", `Remove ${product.name}`);
  remove.addEventListener("click", () => {
    show(element("alert"), "");
    item.remove();
    chosen.delete(product.id);
    updateOrder();
    element("order-title").focus();
  });
  element("chosen").append(item);
  chosen.set(product.id, { product, input, hint });
}

async function createOrder() {
  const rows = [...chosen.values()];
  const order = await call("POST", "/orders", {
    customerId: crypto.randomUUID(),
    currency: rows[0].product.currency,
  });
  for (const { product, input } of rows) {
    await call("POST", `/orders/${order.id}/items`, {
      productId: product.id,
      quantity: Number(input.value),
    });
  }
  return order.id;
}

async function submit() {
  element("submit").disabled = true;
  lock(true);
  show(element("alert"), "");
  try {
    unsubmittedOrder ??= await createOrder();
  } catch (error) {
    show(element("alert"), `${reason(error)} Nothing was ordered. You can try again.`);
    lock(false);
    element("submit").disabled = false;
    return;
  }
  try {
    await call("POST", `/orders/${unsubmittedOrder}/submit`);
  } catch (error) {
    if (error.code !== "order_not_modifiable") {
      show(
        element("alert"),
        `${reason(error)} Your order may not have arrived. Submit it again, it is never ordered twice.`,
      );
      element("submit").disabled = false;
      return;
    }
  }
  shownOrder = unsubmittedOrder;
  history.pushState(null, "", `?order=${shownOrder}`);
  showOrder(shownOrder);
  element("watch-title").focus();
}

async function showShop() {
  element("shop").hidden = false;
  element("submit").addEventListener("click", submit);
  try {
    const products = await call("GET", "/products");
    element("no-products").hidden = products.length > 0;
    for (const product of products) {
      const row = fromTemplate("product-row");
      const button = row.querySelector("button");
      row.querySelector(".name").textContent = product.name;
      row.querySelector(".price").textContent = money(toCents(product.price), product.currency);
      button.setAttribute("aria-label", `Add ${product.name} to order`);
      button.addEventListener("click", () => add(product));
      element("products").append(row);
    }
  } catch (error) {
    show(element("alert"), `${reason(error)} The products could not be loaded. Reload the page to try again.`);
  }
  element("loading").hidden = true;
}

async function showOrder(id) {
  element("shop").hidden = true;
  element("watch").hidden = false;
  element("slow").replaceChildren();
  const end = Date.now() + 30_000;
  let failures = 0;
  while (Date.now() < end) {
    try {
      const order = await call("GET", `/orders/${encodeURIComponent(id)}`);
      const ended = ENDS[`${order.status} ${order.paymentStatus}`];
      const waiting = order.status === "CONFIRMED" ? "Waiting for payment" : "Waiting for stock";
      failures = 0;
      show(element("alert"), "");
      show(element("status"), ended ?? waiting);
      show(element("watch-total"), `Total: ${money(toCents(order.totalAmount), order.currency)}`);
      if (ended) return;
    } catch (error) {
      if (error.status >= 400 && error.status < 500) {
        show(element("alert"), "Order not found");
        return;
      }
      failures += 1;
      if (failures >= 3) show(element("alert"), NO_ANSWER);
    }
    await sleep(500);
  }
  const note = fromTemplate("slow-note");
  note.querySelector("button").addEventListener("click", () => {
    showOrder(id);
    element("watch-title").focus();
  });
  element("slow").append(note);
}

addEventListener("popstate", () => {
  if (orderInAddress() !== shownOrder) location.reload();
});

if (shownOrder) {
  showOrder(shownOrder);
} else {
  showShop();
}
