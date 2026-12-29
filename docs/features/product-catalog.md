# Product catalog

**What it is**: The products, prices and stock of the shop, loaded from a CSV file. Also called "seed data" or "load the products".

**How to reach it**: [start the shop](start-and-stop.md). A new shop has no products until you load them.

**How to use it**

- Load the included file `data/catalog.csv`: `docker compose run --rm load-products`
- Load your own file: put it in `data/`, then run `docker compose run --rm load-products data/my-products.csv`

The file needs the columns `code,name,price,currency,stock`. The rules are in [Use your own products](../DEVELOPMENT.md#use-your-own-products).

**How to check it works**: in a new shop, the last line of the load command is `Loaded 24 products. Added stock for 24 that had none.` Then `curl http://localhost:8080/api/products` lists 24 products. Scripts: `scripts/verify-start.sh` and `scripts/verify.sh`.

**Names to drive it**

| Product | Id | Good for |
|---|---|---|
| Stoneware coffee mug, 12.50 USD | `fdf43539-c122-54c2-b11d-dcea580c2144` | A paid order |
| Electric city bike, 2499.00 USD | `852baa76-a946-5ef1-9315-2ae10f234095` | A declined payment |
| Rechargeable camping lantern, 39.90 USD | `fccb4d2b-f3b6-58f3-b2b7-da4b3226b885` | An order without stock |

The table `inventory_items` in the inventory database has the stock, in `available_quantity` and `reserved_quantity`:
`docker compose exec -T inventory-postgres psql -U inventory_user -d inventory -c "select * from inventory_items"`

**Known limits**

- A second run does not restock. It says `Added stock for 0 that had none.`
- A mistake in the file stops the load with exit code 1 and names the row, for example `row 2: the price '12,50' is not a plain number, use a dot for decimals. Nothing was written.`
- The API shows name, price and currency, but not the stock.
- There is no page or API call to add or change a product.
- Not checked: changing or removing a product that is already loaded, the `--wait` option, and running the script without Docker.
