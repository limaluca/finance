# Banks, closing days and due dates

Every bank is one record in the `banks` table. Each card bank has two days:

- **Closing day** — the last day of purchases included in the bill.
- **Due day** — the day you pay the bill.

The bill is named after the month it is **due**, and the app works out which
month each purchase belongs to from these two days:

| Bank | Closes | Due | A purchase on 15 Dec goes to the bill… |
|---|---|---|---|
| Itaú | 6 | 15 | …closing 6 Jan, due **15 Jan** |
| Inter | 22 | 1 | …closing 22 Dec, due **1 Jan** |
| C6 | 30 | 5 | …closing 30 Dec, due **5 Jan** |
| PicPay | 15 | 20 | …closing 15 Dec, due **20 Dec** |
| Mercado Pago | 12 | 17 | …closing 12 Jan, due **17 Jan** |

Rule: if the due day is **after** the closing day, the bill is due in the same
month it closes. If it is **on or before** the closing day, the bill is due the
following month. Both Itaú and Inter keep the bill months they had before this
change; the test suite checks 1,600 dates against the old rule.

## Settings → Banks used in the app

- **Closes / Due** columns show each card's days.
- **Edit → Save days** changes them. A new value applies to every purchase and
  bill from then on.
- **Add a card bank** takes a name and optionally the two days.
- **Archive** hides a bank from new choices. Its history and its days stay.

## Choosing the card

A reader that belongs to one bank (Itaú, C6, Inter) sets the card
automatically. When the reader is not sure (Apple Wallet, generic list), the
batch stays without a card and the approval page asks you to choose.

- **Upload** (Screenshots page): Card defaults to *detectar pelo template*;
  choose a card only to override the reader.
- **Telegram bot:** Itaú, C6 and Inter screenshots arrive with the detected card
  shown in the reply ("Cartão detectado"). Ambiguous images arrive with *Escolha
  o cartão ao revisar*.
- **Approval page:** "Card for this batch" applies to all rows. Rows can still be
  changed one by one.
- **Manual entry:** the card is required.

Saving a batch with no card is refused.

## Bill reminders

Spending and Summary show **Faturas para pagar**: for each card, only its next
unpaid bill with a total (the nearest due date, from 45 days ago onwards). Paid
bills disappear from the list. Each row shows the due date, whether it is
overdue, today or upcoming, the amount and a **marcar como paga** button.

- The amount is the bill total used everywhere else in the app: net purchases of
  the cycle plus the installments due in that month. Subscriptions are not part
  of a card bill, as before.
- A paid bill disappears from the list. Marking it paid stores the amount at that
  moment.
- Bills from before the app had records (for example, a November bill) show as
  overdue until you mark them. That is intentional: the app cannot know they were
  paid.
