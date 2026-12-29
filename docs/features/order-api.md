# Order API

**What it is**: The HTTP API to place an order and follow it. The [shop page](shop-page.md) uses the same API.

**How to reach it**: [start the shop](start-and-stop.md), [load the products](product-catalog.md), then call `http://localhost:8080/api`.

**How to use it**: send JSON with the header `Content-Type: application/json`. Only the last call needs a login, see [accounts](accounts.md).

| Step | Call | Body |
|---|---|---|
| List products | `GET /products` | |
| Create an order | `POST /orders` | `{"customerId":"11111111-1111-1111-1111-111111111111","currency":"USD"}` |
| Add an item | `POST /orders/<id>/items` | `{"productId":"fdf43539-c122-54c2-b11d-dcea580c2144","quantity":2}` |
| Submit | `POST /orders/<id>/submit` | |
| Read | `GET /orders/<id>` | |
| List your own orders, only with a login | `GET /orders` | |

**How to check it works**: do the steps above, then read the order until it ends. It took about 3 seconds to reach `"status":"CONFIRMED"`, `"paymentStatus":"COMPLETED"` and `"totalAmount":25.00`. Script: `scripts/verify.sh`.

**Names to drive it**

| Order | `status` | `paymentStatus` |
|---|---|---|
| Paid | `CONFIRMED` | `COMPLETED` |
| Free, total 0 | `CONFIRMED` | `NOT_REQUIRED` |
| Declined: bike `852baa76-a946-5ef1-9315-2ae10f234095` | `CANCELLED` | `FAILED` |
| No stock: lantern `fccb4d2b-f3b6-58f3-b2b7-da4b3226b885` | `CANCELLED` | `NOT_STARTED` |

- Refusals: unknown product `404 product_not_found`, other currency `409 currency_mismatch`, quantity 1.5 `400 validation_error`, empty order `409 order_empty`, item after submit `409 order_not_modifiable`, unknown order or an order of another customer `404 not_found`, order list without a login `401 not_logged_in`, call from another website `403 other_website`.
- Tables: `payments` in the payment database, `inventory_items` in the inventory database.

**Known limits**

- Anyone who knows the id of a guest order can read it, and can change it until it is submitted. With a login the sent `customerId` is ignored, but it must still be there.
- Payments are simulated: a total of 1000.00 or more is declined (tried with 2499.00).
- You cannot set the price. A `unitPrice` in the request is ignored.
- Adding an item reserves its stock before you submit. An order that was never submitted still held its stock over a minute later.
- The order list has only submitted orders of the logged-in customer, all at once. There is no call to cancel an order or remove an item.
- Not checked: exactly 1000.00, and `409 concurrent_modification`.
