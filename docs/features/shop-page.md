# Shop page

**What it is**: A web page where you choose products, order them and watch the order until it is paid or cancelled. Also called "the storefront".

**How to reach it**: [start the shop](start-and-stop.md), [load the products](product-catalog.md), then open `http://localhost:3000`.

**How to use it**

1. Choose "Add" next to a product. It appears under "Your order".
2. Change the quantity, or choose "Remove".
3. Choose "Submit order". The address becomes `/?order=<order id>`, and you can open that address again later.
4. Watch "Order status". "Start a new order" goes back to the products.

**How to check it works**: add "Stoneware coffee mug", set the quantity to 2 and see `Total: 25.00 USD`. Submit it. After about 4 seconds the status is `Paid`. Script: `scripts/verify-storefront.sh`.

| Order | Last status |
|---|---|
| Total below 1000.00 | `Paid` |
| Electric city bike, 2499.00 | `Cancelled: payment declined` |
| Rechargeable camping lantern, no stock | `Cancelled: out of stock` |
| Total of 0 | `Paid: free order` |

**Names to drive it**

- Buttons by label: `Add Stoneware coffee mug to order`, `Remove Stoneware coffee mug`, `Submit order`. Quantity field: `Quantity of Stoneware coffee mug`.
- Element ids: `products`, `chosen`, `total`, `submit`, `status`, `watch-total`, `alert`, `no-products`.
- The page calls the [order API](order-api.md) under `/api/` on its own port.

**Known limits**

- An empty shop shows the load command instead of products.
- One order has one currency. Adding a product in another one shows a message like "This order is in USD. Euro notebook is in EUR, so it needs its own order."
- A quantity of 0 shows "Enter a whole number of 1 or more" and turns "Submit order" off.
- An unknown order id shows "Order not found". An order that was never submitted shows "Waiting for stock".
- It has no login and no list of your orders.
- Not checked: the messages when the shop does not answer or an order takes over 30 seconds.
