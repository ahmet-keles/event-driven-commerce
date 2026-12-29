# Feature map

One file per feature, written from the user's side. It tells an agent what the feature is, how to reach it and how to check it, so the agent does not have to search the code first.

A feature file says how to use a feature, not how it is built. Read the code for that.

## One file per feature

`docs/features/<feature>.md`, under 40 lines, with these parts:

- **What it is**: one or two sentences in the user's words, and other names people use for it.
- **How to reach it**: the start command, then the address, page, menu or command.
- **How to use it**: the main steps, with the exact buttons, fields, endpoints or commands.
- **How to check it works**: one step from the outside and the result you must see. Name the script if a `scripts/verify*.sh` covers it.
- **Names to drive it**: element ids or labels, endpoint paths, table or topic names that a check needs.
- **Known limits**: what it does not do.

## Features

Add a row for each feature.

| Feature | File | In one line |
|---|---|---|
| Start, stop and quick start | [start-and-stop.md](start-and-stop.md) | Start the whole shop with one command, change ports, stop it, delete the data |
| Shop page | [shop-page.md](shop-page.md) | Choose products, order them and watch the order in a browser |
| Accounts and login | [accounts.md](accounts.md) | Sign up, log in, see your own orders, log out |
| Order API | [order-api.md](order-api.md) | Place an order and follow it with HTTP calls |
| Product catalog | [product-catalog.md](product-catalog.md) | Load products, prices and stock from a CSV file |
| Dead-letter tool | [dead-letters.md](dead-letters.md) | List messages that failed and send one back |

## Keeping it true

- Change a feature's file in the same pull request that changes how the feature is reached or used.
- Write only what you saw in the running app. Mark anything you did not try as "not checked".
- No secrets, passwords or private notes. This folder is public when the repository is.
