# Dead-letter tool

**What it is**: A command that lists messages a service could not process and sends one back. Such a message is also called a "dead letter", "failed message" or "DLT message".

**How to reach it**: [start the shop](start-and-stop.md), then use a terminal in the project folder. It needs [uv](https://docs.astral.sh/uv/). [Without uv](../QUICK_START.md#look-for-failed-messages) it runs in Docker.

**How to use it**

1. List the waiting messages: `uv run python scripts/dead_letters.py list`
2. Fix the cause.
3. Send one back by its id: `uv run python scripts/dead_letters.py send inventory.events.DLT/0/0`

**How to check it works**: a healthy shop answers `No messages are waiting.` To see a dead letter, send a broken message. Use a shop whose data you can delete, because the broken message stays in the list:

```bash
echo 'not json' | docker compose exec -T kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic inventory.events
```

A few seconds later the list shows an id such as `inventory.events.DLT/0/0`, `service: order-service` and a reason that ends with `Malformed inventory event envelope`. `scripts/verify.sh` covers a real order that failed, was sent back and was then paid.

**Names to drive it**

- Topics: `order.events`, `inventory.events` and `payment.events`, each with a `.DLT` topic.
- An id is `<topic>/<partition>/<offset>`.
- `KAFKA_BOOTSTRAP_SERVERS` is the Kafka address, default `localhost:29092`. Set it if you changed `KAFKA_PORT`.

**Known limits**

- A broken message fails again and comes back with a new id, here `inventory.events.DLT/0/1`.
- The same id cannot be sent twice: `was already sent back. Nothing was sent.`, exit code 1.
- It cannot edit or delete a message, or send several at once.
- For agents: the Docker guard refuses the quick start's Docker command because of `$PWD`. Write the full path instead.
