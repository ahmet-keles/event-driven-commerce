-------------------------- MODULE PaymentDelivery --------------------------
(* One confirmed order on its way to being charged. Any process may crash    *)
(* at any point. Switch Outbox or Ledger off to see why each one is needed.  *)
EXTENDS Naturals

CONSTANTS Outbox, Ledger, MaxCopies, MaxCrashes

VARIABLES
  confirmed,  \* order-service committed the order
  toSend,     \* the event still has to be sent: an outbox row, or only memory
  copies,     \* copies of the event in Kafka
  offset,     \* copies payment-service has finished with
  recorded,   \* the event id is in processed_events
  charges,    \* how many times the customer was charged
  crashes

vars == <<confirmed, toSend, copies, offset, recorded, charges, crashes>>

Init == /\ confirmed = FALSE /\ toSend = FALSE /\ copies = 0 /\ offset = 0
        /\ recorded = FALSE /\ charges = 0 /\ crashes = 0

Confirm == /\ ~confirmed /\ confirmed' = TRUE /\ toSend' = TRUE
           /\ UNCHANGED <<copies, offset, recorded, charges, crashes>>

Send == /\ toSend /\ copies < MaxCopies /\ copies' = copies + 1
        /\ UNCHANGED <<confirmed, toSend, offset, recorded, charges, crashes>>

MarkSent == /\ toSend /\ copies > 0 /\ toSend' = FALSE
            /\ UNCHANGED <<confirmed, copies, offset, recorded, charges, crashes>>

\* Charging and recording the event id are one database transaction.
Charge == /\ offset < copies /\ charges < 3
          /\ IF Ledger /\ recorded
               THEN UNCHANGED <<charges, recorded>>
               ELSE charges' = charges + 1 /\ recorded' = TRUE
          /\ UNCHANGED <<confirmed, toSend, copies, offset, crashes>>

CommitOffset == /\ offset < copies /\ recorded /\ offset' = offset + 1
                /\ UNCHANGED <<confirmed, toSend, copies, recorded, charges, crashes>>

\* An outbox row survives a crash. An event held only in memory does not.
OrderServiceCrash == /\ crashes < MaxCrashes /\ crashes' = crashes + 1
                     /\ toSend' = (toSend /\ Outbox)
                     /\ UNCHANGED <<confirmed, copies, offset, recorded, charges>>

Next == Confirm \/ Send \/ MarkSent \/ Charge \/ CommitOffset \/ OrderServiceCrash

Spec == Init /\ [][Next]_vars
        /\ WF_vars(Send) /\ WF_vars(MarkSent) /\ WF_vars(Charge) /\ WF_vars(CommitOffset)

----------------------------------------------------------------------------
NeverChargedTwice == charges <= 1
ConfirmedOrderIsCharged == confirmed ~> (charges >= 1)
=============================================================================
