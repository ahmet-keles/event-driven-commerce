# Accounts and login

**What it is**: A customer can sign up with an email and a password, log in, see their own orders and log out. Ordering without an account still works; that is a "guest order". Also called "customer accounts" or "sign in".

**How to reach it**: [start the shop](start-and-stop.md), then use the buttons at the top of `http://localhost:3000`, or call `/api` on that port or on `http://localhost:8080`.

**How to use it**

| You want to | On the page | Call | Answer |
|---|---|---|---|
| Sign up | "Sign up" | `POST /accounts` with `{"email":"<email>","password":"<password>"}` | `201`, not logged in yet |
| Log in | "Log in" | `POST /session` with the same body | `200` and the cookie `SESSION` |
| See who is logged in | the email at the top | `GET /session` | `{"email":"<email>"}` or `{"email":null}` |
| See your orders | "Your orders" | `GET /orders` | your submitted orders, newest first |
| Log out | "Log out" | `DELETE /session` | `204` |

With curl and a login cookie, also send `-H "Origin: http://localhost:8080"` on calls that change something. Without it they get `403`.

**How to check it works**: sign up with a password of 15 characters or more and log in. Submit an order. It is in "Your orders". Log out and open `/?order=<order id>`: the page says "Order not found".

**Names to drive it**

- Element ids: `log-in`, `sign-up`, `email`, `your-orders`, `log-out`, `email-field`, `password-field`, `alert`.
- Refusals: `400 validation_error`, `401 login_failed`, `401 not_logged_in`, `403 other_website`, `409 email_taken`, `429 too_many_attempts`, `503 too_busy`. Another customer's order: `404 not_found`.
- Tables in the order database: `accounts`, `login_throttle`, `spring_session`, and `orders.account_id`, which is empty for a guest order.

**Known limits**

- A password has 15 to 128 characters. After 10 wrong ones the email waits 15 minutes. There is no limit per network address.
- A login ends after 24 hours without use and after 7 days at most. Closing the browser does not end it. Logging out ends it on that device only.
- Nobody checks that the email is yours. You cannot change or reset a password, so a forgotten one means a lost account.
- An email must be plain ASCII: `é@example.com` is refused. The order list has no pages.
- An order started as a guest stays a guest order. Anyone with its id can open it.
- On your computer the cookie also works without HTTPS. The shop must not go public yet.
- Not checked: Safari and Firefox, and a real HTTPS proxy.
