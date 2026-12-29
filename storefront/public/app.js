const ENDS = {
  "CONFIRMED COMPLETED": "Paid",
  "CONFIRMED NOT_REQUIRED": "Paid: free order",
  "CANCELLED FAILED": "Cancelled: payment declined",
  "CANCELLED NOT_STARTED": "Cancelled: out of stock",
};
const NO_ANSWER = "The shop is not answering.";
const SUBMIT_AGAIN = "Your order may not have arrived. Submit it again, it is never ordered twice.";
const LOOK_FIRST = "Your last order may have arrived. Log in and look in your orders before you order again.";

const SHORTEST_PASSWORD = 15;
const LONGEST_PASSWORD = 128;
const PASSWORD_RULE = `Use at least ${SHORTEST_PASSWORD} characters.`;
const LOG_IN = { title: "Log in", path: "/session", autocomplete: "current-password", hint: "" };
const SIGN_UP = {
  title: "Sign up",
  path: "/accounts",
  autocomplete: "new-password",
  hint: PASSWORD_RULE,
};
const ACCOUNT_ERRORS = {
  login_failed: "Email or password is wrong.",
  too_many_attempts: "Too many tries. Wait 15 minutes and try again.",
  email_taken: "This email already has an account.",
};

const element = (id) => document.getElementById(id);
const sleep = (milliseconds) => new Promise((done) => setTimeout(done, milliseconds));
const fromTemplate = (id) => element(id).content.cloneNode(true);

const orderInAddress = () => new URLSearchParams(location.search).get("order");

const chosen = new Map();
let shownOrder = orderInAddress();
let unsubmittedOrder = null;
let visitor = null;
let watchRound = 0;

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
    if (response.status === 204) return null;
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

function hasEnded(order) {
  return `${order.status} ${order.paymentStatus}` in ENDS;
}

function stateOf(order) {
  if (hasEnded(order)) return ENDS[`${order.status} ${order.paymentStatus}`];
  return order.status === "CONFIRMED" ? "Waiting for payment" : "Waiting for stock";
}

function totalOf(order) {
  return money(toCents(order.totalAmount), order.currency);
}

function lock(locked) {
  for (const fieldset of document.querySelectorAll("#shop fieldset")) fieldset.disabled = locked;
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
  const guestId = crypto.randomUUID();
  const { id, customerId } = await call("POST", "/orders", {
    customerId: guestId,
    currency: rows[0].product.currency,
  });
  const order = { id, customer: null };
  if (customerId !== guestId) {
    order.customer = visitor ?? customerId;
    if (visitor === null) findVisitor(order);
  }
  for (const { product, input } of rows) {
    await call("POST", `/orders/${order.id}/items`, {
      productId: product.id,
      quantity: Number(input.value),
    });
  }
  return order;
}

async function findVisitor(order) {
  const email = await currentEmail();
  if (email === null || visitor !== null) return;
  showVisitor(email);
  order.customer = email;
}

async function loginChanged() {
  if (visitor === null) return false;
  const { email } = await call("GET", "/session");
  if (email === visitor) return false;
  changeLogin(
    email,
    "Your login has ended, so nothing was ordered. Check the login at the top, then submit again.",
  );
  return true;
}

async function submit() {
  element("submit").disabled = true;
  lock(true);
  show(element("alert"), "");
  try {
    if (!unsubmittedOrder && (await loginChanged())) {
      lock(false);
      element("submit").disabled = false;
      return;
    }
    unsubmittedOrder ??= await createOrder();
  } catch (error) {
    show(element("alert"), `${reason(error)} Nothing was ordered. You can try again.`);
    lock(false);
    element("submit").disabled = false;
    return;
  }
  const order = unsubmittedOrder;
  try {
    await call("POST", `/orders/${order.id}/submit`);
  } catch (error) {
    if (error.status === 404 && order.customer) {
      changeLogin(null, "Your login has ended.");
      return;
    }
    if (error.code !== "order_not_modifiable") {
      show(element("alert"), `${reason(error)} ${unsubmittedOrder ? SUBMIT_AGAIN : LOOK_FIRST}`);
      element("submit").disabled = false;
      return;
    }
  }
  shownOrder = order.id;
  unsubmittedOrder = null;
  history.pushState(null, "", `?order=${shownOrder}`);
  showOrder(shownOrder);
  element("watch-title").focus();
}

async function showShop() {
  element("shop").hidden = false;
  element("submit").addEventListener("click", async () => {
    element("visitor").disabled = true;
    await submit();
    element("visitor").disabled = false;
  });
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

async function showOrder(
  id,
  notFound = "Order not found. If it was ordered with an account, log in to that account to see it.",
) {
  const round = ++watchRound;
  show(element("alert"), "");
  show(element("status"), "");
  show(element("watch-total"), "");
  element("shop").hidden = true;
  element("watch").hidden = false;
  element("slow").replaceChildren();
  const end = Date.now() + 30_000;
  let failures = 0;
  while (Date.now() < end) {
    try {
      const order = await call("GET", `/orders/${encodeURIComponent(id)}`);
      if (round !== watchRound) return;
      if (failures >= 3) show(element("alert"), "");
      failures = 0;
      show(element("status"), stateOf(order));
      show(element("watch-total"), `Total: ${totalOf(order)}`);
      if (hasEnded(order)) return;
    } catch (error) {
      if (round !== watchRound) return;
      if (error.status >= 400 && error.status < 500) {
        show(element("alert"), notFound);
        return;
      }
      failures += 1;
      if (failures >= 3) show(element("alert"), NO_ANSWER);
    }
    await sleep(500);
    if (round !== watchRound) return;
  }
  const note = fromTemplate("slow-note");
  note.querySelector("button").addEventListener("click", () => {
    showOrder(id);
    element("watch-title").focus();
  });
  element("slow").append(note);
}

function resetAlert() {
  show(element("alert"), unsubmittedOrder ? SUBMIT_AGAIN : "");
}

function showVisitor(email) {
  visitor = email;
  element("guest").hidden = email !== null;
  element("customer").hidden = email === null;
  show(element("email"), email ?? "");
  element("account").replaceChildren();
}

function focusHeader() {
  element(visitor === null ? "log-in" : "your-orders").focus();
}

function changeLogin(email, message) {
  showVisitor(email);
  if (shownOrder) showOrder(shownOrder, message);
  const owner = unsubmittedOrder?.customer ?? null;
  const dropped = owner !== null && owner !== email;
  if (dropped) {
    unsubmittedOrder = null;
    lock(false);
    updateOrder();
  }
  const pending = unsubmittedOrder ? SUBMIT_AGAIN : "";
  show(element("alert"), `${message ?? ""} ${dropped ? LOOK_FIRST : pending}`.trim());
}

async function currentEmail() {
  try {
    return (await call("GET", "/session")).email;
  } catch {
    return null;
  }
}

function openPanel(template) {
  resetAlert();
  element("account").replaceChildren(fromTemplate(template));
  const panel = element("account").firstElementChild;
  panel.querySelector(".close").addEventListener("click", () => {
    resetAlert();
    panel.remove();
    focusHeader();
  });
  return panel;
}

function openForm(kind, email, note = "") {
  const form = openPanel("account-form");
  const fields = form.elements;
  show(element("account-title"), kind.title);
  show(element("account-note"), note);
  show(element("password-hint"), kind.hint);
  show(form.querySelector(".primary"), kind.title);
  fields.email.value = email;
  fields.password.autocomplete = kind.autocomplete;
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (kind === LOG_IN || passwordFits(fields.password)) sendForm(form, kind);
  });
  (email ? fields.password : fields.email).focus();
}

function passwordFits(field) {
  const length = [...field.value].length;
  const tooLong = length > LONGEST_PASSWORD;
  const fits = length >= SHORTEST_PASSWORD && !tooLong;
  field.setAttribute("aria-invalid", String(!fits));
  show(
    element("password-hint"),
    tooLong ? `Use at most ${LONGEST_PASSWORD} characters.` : PASSWORD_RULE,
  );
  if (!fits) field.focus();
  return fits;
}

async function sendForm(form, kind) {
  const { email, password } = form.elements;
  const button = form.querySelector(".primary");
  button.disabled = true;
  resetAlert();
  let account;
  try {
    account = await call("POST", kind.path, { email: email.value, password: password.value });
  } catch (error) {
    if (!form.isConnected) return;
    show(element("alert"), ACCOUNT_ERRORS[error.code] ?? `${reason(error)} You can try again.`);
    button.disabled = false;
    (error.code === "email_taken" ? email : password).focus();
    return;
  }
  password.value = "";
  if (kind === LOG_IN) {
    changeLogin(account.email);
    focusHeader();
  } else if (form.isConnected) {
    openForm(LOG_IN, account.email, "Account created. Log in to continue.");
  }
}

async function logOut() {
  const button = element("log-out");
  button.disabled = true;
  try {
    await call("DELETE", "/session");
  } catch (error) {
    show(element("alert"), `${reason(error)} You may still be logged in. Log out again.`);
    button.disabled = false;
    button.focus();
    return;
  }
  button.disabled = false;
  changeLogin(null);
  focusHeader();
}

async function showOrders() {
  const panel = openPanel("order-list");
  element("account-title").focus();
  let orders;
  try {
    orders = await call("GET", "/orders");
  } catch (error) {
    if (!panel.isConnected) return;
    if (error.status === 401) {
      changeLogin(null, "Your login has ended. Log in again to see your orders.");
    } else {
      panel.remove();
      show(element("alert"), `${reason(error)} Your orders could not be loaded. You can try again.`);
    }
    focusHeader();
    return;
  }
  if (!panel.isConnected) return;
  show(element("account-note"), orders.length > 0 ? "" : "No orders yet.");
  for (const order of orders) {
    const row = fromTemplate("order-row");
    const link = row.querySelector("a");
    const date = new Date(order.createdAt);
    link.href = `?order=${encodeURIComponent(order.id)}`;
    link.textContent = `Order of ${date.toLocaleString("en", { dateStyle: "medium", timeStyle: "short" })}`;
    row.querySelector(".state").textContent = stateOf(order);
    row.querySelector(".price").textContent = totalOf(order);
    panel.querySelector("ul").append(row);
  }
}

function typedEmail() {
  return document.querySelector("#email-field")?.value ?? "";
}

addEventListener("popstate", () => {
  if (orderInAddress() !== shownOrder) location.reload();
});

addEventListener("pageshow", async (event) => {
  if (!event.persisted) return;
  element("account").replaceChildren();
  const email = await currentEmail();
  if (email !== visitor) changeLogin(email);
});

element("log-in").addEventListener("click", () => openForm(LOG_IN, typedEmail()));
element("sign-up").addEventListener("click", () => openForm(SIGN_UP, typedEmail()));
element("your-orders").addEventListener("click", showOrders);
element("log-out").addEventListener("click", logOut);
currentEmail().then(showVisitor);

if (shownOrder) {
  showOrder(shownOrder);
} else {
  showShop();
}
