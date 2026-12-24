# Payment delivery model

`PaymentDelivery.tla` describes how one confirmed order gets charged, without the Java code. The TLC tool tries every possible order of events, within small limits: 1 order, 3 copies of the event and 2 crashes.

Run it with `bash scripts/model-check.sh`.

| Design | Result |
|---|---|
| As built: outbox and `processed_events` ledger | charged exactly once |
| Without the outbox | a crash can lose the event, so the order is never charged |
| Without the ledger | a repeated event charges twice |

This checks the design, not the Java. The tests check the Java. In the real service, `payments.order_id` is also unique, which is a second protection against charging twice that this model leaves out.
