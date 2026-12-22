"""Checks screenshot parsing rules and the small Overview proof of concept.

Guards three things that are easy to break when a parser is added or tweaked:
the dispatcher in `parsing.parse_screenshot` picking the wrong reader, the
merchant canonicalisation rules over- or under-matching, and the same purchase
read from two different screenshot formats still colliding as a duplicate.

    tools/check_parsers.py
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import categorize, dedupe, statement               # noqa: E402
from app.merchants import canonical                        # noqa: E402
from app.ocr.base import TextBox                           # noqa: E402
from app.parsing import (ParsedTransaction, parse_screenshot,
                         reconcile_screenshot_dates)        # noqa: E402

TODAY = date(2026, 9, 16)       # a Wednesday

# --- the three screenshot shapes, as OCR lines -----------------------------

WALLET = """\
Latest Transactions
Sesc Turismo R$ 13,51
São Luís, MA
4 hours ago
IFD* 53.700.820 Elizabe R$ 43,89
Sunday
Uber R$ 5,94 ›
Apple Pay
Saturday
99 R$ 8,33
Apple Pay
Saturday
"""

NOTIFICATION = """\
Compra no crédito Sun, 19:26
Olá, Lucas. Você acaba de comprar R$ 43,89 em IFD*53.700.820 ELIZABE. A compra
foi no crédito nacional, com o cartão final 9523.
Compra no crédito Sat, 08:04
Olá, Lucas. Você acaba de comprar R$ 8,33 em 99*99APP. A compra foi no crédito
nacional, com o cartão final 9523.
Quer tirar R$ 5,94 da sua fatura? Aproveite agora.
"""

# The statement list is recognised by its shape, so indentation matters here:
# leading spaces below become a real x offset (see `as_boxes`).
STATEMENT = """\
Faturas
Domingo, 13 de set
    Restaurantes
    -R$ 43,89
    IFD*53.700.820 ELIZABE SAO LUIS MA
Sabado, 12 de set
    Transporte
    -R$ 8,33
    99*99APP SAO PAULO SP
Total: R$ 52,22
"""

# name | sample | which parser must handle it | expected (date, merchant, cents)
CASES = [
    ("wallet", WALLET, "wallet", [
        ("2026-09-16", "Sesc Turismo", 1351),
        ("2026-09-13", "iFood", 4389),
        ("2026-09-12", "Uber", 594),
        ("2026-09-12", "99", 833),
    ]),
    ("notification", NOTIFICATION, "notification", [
        ("2026-09-13", "iFood", 4389),
        ("2026-09-12", "99", 833),
    ]),
    ("statement", STATEMENT, "statement", [
        ("2026-09-13", "iFood", 4389),
        ("2026-09-12", "99", 833),
    ]),
]

# The same purchase as every format reads it. Whichever one arrives second
# (a different screenshot) must be caught as an exact duplicate. Same vendor
# and amount on a *different* day is a new purchase.
DEDUPE_CASES = [
    ("wallet row",       "iFood", 4389, "2026-09-13"),
    ("notification row", "IFD*53.700.820 ELIZABE", 4389, "2026-09-13"),
    ("statement row",    "IFD*53.700.820 ELIZABE SAO LUIS BR", 4389, "2026-09-13"),
    ("typed by hand",    "ifood", 4389, "2026-09-13"),
    ("typed with space", "I Food", 4389, "2026-09-13"),
]

# merchant text -> what it should be stored as
NAME_CASES = [
    ("IFD* 53.700.820 Elizabe", "iFood"),
    ("IFD Sal Parrilla", "iFood"),
    ("iFood", "iFood"),
    ("IFOOD CLUBE", "iFood"),
    ("Uber", "Uber"),
    ("UBER   *TRIP HELP.UBER.CO", "Uber"),
    ("Uber Eats", "Uber"),
    ("99", "99"),
    ("99*99APP", "99"),
    ("99POP", "99"),
    # Names that must be left alone.
    ("Ponto Lagoa", "Ponto Lagoa"),
    ("ArmazemDoCampo", "ArmazemDoCampo"),
    ("Cyber Cafe", "Cyber Cafe"),          # contains "uber" but not as a word
    ("Sesc Turismo", "Sesc Turismo"),
    ("Loja 99 Centro", "Loja 99 Centro"),  # 99 not at the start
]


def as_boxes(text: str) -> list[TextBox]:
    """Turns a text sample into OCR boxes, one line each.

    Leading spaces become a left offset, because the statement parser tells rows
    from date headers by how far they are indented.
    """
    boxes = []
    for index, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        boxes.append(TextBox(text=line.strip(), x=0.25 if indent else 0.0,
                             y=index / 1000, width=0.7, height=0.001,
                             confidence=1.0))
    return boxes


def main() -> None:
    failures = 0

    print("screenshot formats")
    for name, sample, want_parser, expected in CASES:
        parsed = parse_screenshot(as_boxes(sample), reference_date=TODAY,
                                  today=TODAY)
        got = [(t.occurred_on, t.merchant, t.amount_cents) for t in parsed]
        used = parsed[0].source_format if parsed else "none"
        ok = got == expected and used == want_parser
        failures += 0 if ok else 1
        print(f"  {name:<14} read by {used:<13} {'ok' if ok else 'FAILED'}")
        if not ok:
            if used != want_parser:
                print(f"   wanted the {want_parser} parser")
            print("   expected:")
            for row in expected:
                print(f"     {row}")
            print("   got:")
            for row in got:
                print(f"     {row}")

    print("\nItaú Movimentações template")
    itau_sample = """\
22 de novembro
Mercado Central
R$ 12,00
Cartão físico
Sesc Turismo
R$ 25,09
Cartão físico
"""
    itau_boxes = []
    for index, text in enumerate(itau_sample.splitlines()):
        if not text.strip():
            continue
        x = 0.88 if text.startswith("R$") else 0.05
        itau_boxes.append(TextBox(text=text, x=x, y=index / 100,
                                  width=0.1, height=0.005, confidence=0.99))
    itau_rows = parse_screenshot(itau_boxes, reference_date=date(2026, 11, 23),
                                 today=date(2026, 11, 23))
    itau_got = [(t.occurred_on, t.merchant, t.amount_cents, t.bank, t.source_format)
                for t in itau_rows]
    itau_expected = [
        ("2026-11-22", "Mercado Central", 1200, "Itaú", "itau"),
        ("2026-11-22", "Sesc Turismo", 2509, "Itaú", "itau"),
    ]
    ok = itau_got == itau_expected
    failures += 0 if ok else 1
    print(f"  bank-specific reader + two dated purchases  {'ok' if ok else f'FAILED: {itau_got!r}'}")

    print("\nItaú card timeline template")
    timeline_sample = """\
Linha do tempo do cartão
Hoje, 7 de dezembro
Apple pay
Uber Uber * Pending
R$ 18,91
Apple pay
99 Cancelada
R$ 7,50
Apple pay
M V F De Araujo Otico
R$ 500,00 em 3x
Apple pay
Uber Uber * Pending Negada
R$ 11,90
Ontem, 6 de dezembro
Apple pay
Uber Uber *trip Help.u
R$ 8,92
Apple pay
DI *uberrides Cancelada
R$ 11,90
Apple pay
Spazio Mateus
R$ 44,00
"""
    timeline_rows = parse_screenshot(
        as_boxes(timeline_sample), reference_date=date(2026, 12, 7),
        today=date(2026, 12, 7), enabled_templates={"itau"})
    timeline_got = [(t.occurred_on, t.merchant, t.amount_cents, t.source_format)
                    for t in timeline_rows]
    timeline_expected = [
        ("2026-12-07", "Uber", 1891, "itau-timeline"),
        ("2026-12-07", "M V F De Araujo Otico", 50000, "itau-timeline"),
        ("2026-12-06", "Uber", 892, "itau-timeline"),
        ("2026-12-06", "Spazio Mateus", 4400, "itau-timeline"),
    ]
    ok = timeline_got == timeline_expected
    failures += 0 if ok else 1
    print(f"  grouped dates, installments, canceled rows  "
          f"{'ok' if ok else f'FAILED: {timeline_got!r}'}")

    print("\nC6 Transações template")
    c6_sample = """\
Transações
Fatura Atual Últimas 3 faturas Compras
Fatura de setembro Aberta
13/09
IFD*ESPETIN DE RUA
PRI
R$ 34,49
Cartão final 6925
12/09
99
R$ 13,40
Cartão final 6925
12/09
PAGUE MENOS 1442
R$ 115,99
Cartão final 6925
12/09
99 Negada
R$ 10,20
Cartão final 6925
12/09
Inclusão de Pagamento
R$ 54,63
Cartão final 1139
14/09
CEA SLS 439 ECPC
SAO LUI Parcela 1 de 2
R$ 59,99
Cartão final 6925
"""
    c6_rows = parse_screenshot(
        as_boxes(c6_sample), reference_date=date(2026, 9, 16),
        today=date(2026, 9, 16), enabled_templates={"c6"})
    c6_got = [(t.occurred_on, t.merchant, t.amount_cents,
               t.installment_number, t.installment_total, t.source_format, t.bank)
              for t in c6_rows]
    c6_expected = [
        ("2026-09-13", "iFood", 3449, None, None, "c6", "C6"),
        ("2026-09-12", "99", 1340, None, None, "c6", "C6"),
        ("2026-09-12", "PAGUE MENOS 1442", 11599, None, None, "c6", "C6"),
        ("2026-09-14", "CEA SLS 439 ECPC SAO LUI", 5999, 1, 2, "c6", "C6"),
    ]
    ok = c6_got == c6_expected
    failures += 0 if ok else 1
    print(f"  C6 layout, extra merchant, installment tag, skips declined/payment  "
          f"{'ok' if ok else f'FAILED: {c6_got!r}'}")

    # A Telegram banner can cover the "Transações" title; the bill tabs and the
    # card-suffix line still identify the C6 screen.
    c6_covered = "\n".join(line for line in c6_sample.splitlines()
                           if line.strip() != "Transações")
    covered_rows = parse_screenshot(
        as_boxes(c6_covered), reference_date=date(2026, 9, 16),
        today=date(2026, 9, 16), enabled_templates={"c6"})
    ok = (len(covered_rows) == 4
          and all(row.source_format == "c6" for row in covered_rows))
    failures += 0 if ok else 1
    print(f"  title covered by banner still read as C6  "
          f"{'ok' if ok else f'FAILED: {[(r.merchant, r.source_format) for r in covered_rows]!r}'}")

    print("\nItaú refunds/estornos")
    refund_sample = """\
22 de novembro
Redução mensalidade - plano do cartão
-R$ 23,75
Cartão físico
"""
    refund_boxes = []
    for index, text in enumerate(refund_sample.splitlines()):
        if not text.strip():
            continue
        x = 0.85 if "R$" in text else 0.05
        refund_boxes.append(TextBox(text=text, x=x, y=index / 100,
                                    width=0.1, height=0.005, confidence=0.99))
    refund_rows = parse_screenshot(
        refund_boxes, reference_date=date(2026, 11, 22),
        today=date(2026, 11, 22), enabled_templates={"itau"})
    refund_got = [(t.occurred_on, t.merchant, t.amount_cents, t.source_format)
                  for t in refund_rows]
    refund_expected = [
        ("2026-11-22", "Redução mensalidade - plano do cartão", -2375, "itau"),
    ]
    ok = refund_got == refund_expected
    failures += 0 if ok else 1
    print(f"  negative amount kept as a credit  "
          f"{'ok' if ok else f'FAILED: {refund_got!r}'}")

    print("\nItaú timeline bill-summary card")
    summary_sample = """\
Linha do tempo do cartão
Hoje, 9 de dezembro
Apple pay
Lavanderia 60 Minutos
R$ 15,00
Ontem, 8 de dezembro
Fatura Fechada
R$ 2.173,40
Vence em 15/12/2026
7 de dezembro
Apple pay
Armazzem Be Life
R$ 29,96
"""
    summary_boxes = []
    for index, text in enumerate(summary_sample.splitlines()):
        if not text.strip():
            continue
        x = 0.85 if "R$" in text else 0.05
        summary_boxes.append(TextBox(text=text, x=x, y=index / 100,
                                     width=0.1, height=0.005, confidence=0.99))
    summary_rows = parse_screenshot(
        summary_boxes, reference_date=date(2026, 12, 9),
        today=date(2026, 12, 9), enabled_templates={"itau"})
    summary_got = [(t.occurred_on, t.merchant, t.amount_cents)
                   for t in summary_rows]
    summary_expected = [
        ("2026-12-09", "Lavanderia 60 Minutos", 1500),
        ("2026-12-07", "Armazzem Be Life", 2996),
    ]
    ok = summary_got == summary_expected
    failures += 0 if ok else 1
    print(f"  'Fatura Fechada' total ignored  "
          f"{'ok' if ok else f'FAILED: {summary_got!r}'}")

    print("\nduplicates across sources")
    # The first reading is what is already saved; every other way of feeding the
    # same purchase in a later screenshot has to be recognised as the same thing.
    first = DEDUPE_CASES[0]
    index = dedupe.Index()
    index.add(first[3], canonical(first[1]), first[2], where="system")
    for label, merchant, cents, day in DEDUPE_CASES[1:]:
        tx = ParsedTransaction(merchant=canonical(merchant), amount_cents=cents,
                               occurred_on=day, source_image=label)
        dedupe.annotate([tx], index)
        ok = tx.duplicate_kind == "exact"
        failures += 0 if ok else 1
        print(f"  {label:<18} -> {tx.merchant:<8} "
              f"{tx.duplicate_kind or 'not flagged':<12} "
              f"{'ok' if ok else 'FAILED (wanted exact)'}")

    # A different day, or a different amount, must not be swallowed.
    for label, merchant, cents, day in [("other day", "iFood", 4389, "2026-09-14"),
                                        ("other amount", "iFood", 4300, "2026-09-13")]:
        tx = ParsedTransaction(merchant=canonical(merchant), amount_cents=cents,
                               occurred_on=day, source_image=label)
        dedupe.annotate([tx], index)
        ok = tx.duplicate_kind != "exact"
        failures += 0 if ok else 1
        print(f"  {label:<18} -> {tx.duplicate_kind or 'kept':<12} "
              f"{'ok' if ok else 'FAILED (must not block)'}")

    print("\nsame-day repeats are duplicates; different dates are not")
    rides = dedupe.Index()
    shot_a = [
        ParsedTransaction(merchant="99", amount_cents=810, occurred_on="2026-09-13",
                          source_image="wallet-a"),
        ParsedTransaction(merchant="99", amount_cents=810, occurred_on="2026-09-13",
                          source_image="wallet-a"),
        ParsedTransaction(merchant="99", amount_cents=810, occurred_on="2026-09-14",
                          source_image="wallet-a"),
    ]
    dedupe.annotate(shot_a, rides)
    kept = [tx for tx in shot_a if tx.duplicate_kind != "exact"]
    ok = len(kept) == 2
    failures += 0 if ok else 1
    print(f"  two 8,10 on one day plus one the next  "
          f"{'ok' if ok else 'FAILED (wanted one same-day row blocked)'}")

    shot_b = [
        ParsedTransaction(merchant="99", amount_cents=810, occurred_on="2026-09-13",
                          source_image="wallet-b"),
        ParsedTransaction(merchant="99", amount_cents=810, occurred_on="2026-09-13",
                          source_image="wallet-b"),
    ]
    dedupe.annotate(shot_b, rides)
    blocked = [tx for tx in shot_b if tx.duplicate_kind == "exact"]
    ok = len(blocked) == 2
    failures += 0 if ok else 1
    print(f"  same two trips on a later overlapping shot  "
          f"{'ok' if ok else 'FAILED (wanted both exact)'}")

    # A screenshot-taken fallback date is not evidence of a same-day duplicate.
    rides2 = dedupe.Index()
    firm = ParsedTransaction(merchant="99", amount_cents=810,
                             occurred_on="2026-09-21", date_source="header",
                             source_image="shot-firm")
    weak = ParsedTransaction(merchant="99", amount_cents=810,
                             occurred_on="2026-09-21", date_source="fallback",
                             source_image="shot-weak")
    dedupe.annotate([firm], rides2)
    dedupe.annotate([weak], rides2)
    ok = weak.duplicate_kind == "" and firm.duplicate_kind != "exact"
    failures += 0 if ok else 1
    print(f"  fallback date vs earlier real date  "
          f"{'ok' if ok else 'FAILED (fallback must not block)'}")

    print("\nadjacent screenshot date inference")
    unresolved = ParsedTransaction(merchant="Market A", amount_cents=1234,
                                   occurred_on="2026-09-21", date_source="fallback")
    visible = ParsedTransaction(merchant="Market A", amount_cents=1234,
                                occurred_on="2026-09-20", date_source="header")
    reconcile_screenshot_dates([[unresolved], [visible]])
    ok = (unresolved.occurred_on, unresolved.date_source) == ("2026-09-20", "adjacent")
    failures += 0 if ok else 1
    print(f"  same purchase gets the visible date  {'ok' if ok else 'FAILED'}")

    guessed = ParsedTransaction(merchant="99", amount_cents=810,
                                occurred_on="2026-09-25", date_source="guess")
    next_day = ParsedTransaction(merchant="99", amount_cents=810,
                                 occurred_on="2026-09-26", date_source="header")
    reconcile_screenshot_dates([[guessed], [next_day]])
    ok = (guessed.occurred_on, guessed.date_source) == ("2026-09-25", "guess")
    failures += 0 if ok else 1
    print(f"  visible-header guess beats a coincidental later ride  "
          f"{'ok' if ok else 'FAILED'}")

    unresolved = ParsedTransaction(merchant="Market A", amount_cents=1234,
                                   occurred_on="2026-09-21", date_source="fallback")
    visible = ParsedTransaction(merchant="Market A", amount_cents=1234,
                                occurred_on="2026-09-20", date_source="header")
    reconcile_screenshot_dates([[visible], [unresolved]])
    ok = (unresolved.occurred_on, unresolved.date_source) == ("2026-09-20", "adjacent")
    failures += 0 if ok else 1
    print(f"  selected-file order can be reversed  {'ok' if ok else 'FAILED'}")

    unresolved = ParsedTransaction(merchant="Market B", amount_cents=1234,
                                   occurred_on="2026-09-21", date_source="fallback")
    visible = ParsedTransaction(merchant="Other", amount_cents=999,
                                occurred_on="2026-09-20", date_source="header")
    reconcile_screenshot_dates([[unresolved], [visible]])
    ok = unresolved.date_source == "fallback"
    failures += 0 if ok else 1
    print(f"  no matching purchase stays unresolved  {'ok' if ok else 'FAILED'}")

    unresolved = ParsedTransaction(merchant="Market C", amount_cents=1234,
                                   occurred_on="2026-09-21", date_source="fallback")
    alternatives = [
        ParsedTransaction(merchant="Market C", amount_cents=1234,
                           occurred_on="2026-09-20", date_source="header"),
        ParsedTransaction(merchant="Market C", amount_cents=1234,
                           occurred_on="2026-09-19", date_source="header"),
    ]
    reconcile_screenshot_dates([[unresolved], alternatives])
    ok = unresolved.date_source == "fallback"
    failures += 0 if ok else 1
    print(f"  conflicting next-screen dates stay unresolved  "
          f"{'ok' if ok else 'FAILED'}")

    undated = [ParsedTransaction(merchant=f"Market {n}", amount_cents=1000 + n,
                                 occurred_on="2026-09-21", date_source="fallback",
                                 source_format="statement") for n in range(6)]
    anchor = ParsedTransaction(merchant="Anchor", amount_cents=500,
                               occurred_on="2026-09-30", date_source="header",
                               source_format="statement")
    reconcile_screenshot_dates([undated, [anchor]])
    ok = all((tx.occurred_on, tx.date_source) == ("2026-10-01", "adjacent")
             for tx in undated)
    failures += 0 if ok else 1
    print(f"  six undated statement rows use next date +1  "
          f"{'ok' if ok else 'FAILED'}")

    undated = [ParsedTransaction(merchant=f"Market {n}", amount_cents=1000 + n,
                                 occurred_on="2026-09-21", date_source="fallback",
                                 source_format="statement") for n in range(7)]
    reconcile_screenshot_dates([undated, [anchor]])
    ok = all(tx.date_source == "fallback" for tx in undated)
    failures += 0 if ok else 1
    print(f"  more than six undated rows remain unresolved  "
          f"{'ok' if ok else 'FAILED'}")

    print("\nstatement one-day header inference")
    sample = """\
Faturas
    Supermercado
    -R$ 10,00
    MERCADO A
    Restaurantes
    -R$ 20,00
    RESTAURANTE B
Domingo, 13 de set
    Supermercado
    -R$ 30,00
    MERCADO C
"""
    parsed = parse_screenshot(as_boxes(sample), reference_date=TODAY, today=TODAY)
    ok = (len(parsed) == 3 and parsed[0].occurred_on == "2026-09-14"
          and parsed[1].occurred_on == "2026-09-14"
          and parsed[2].occurred_on == "2026-09-13")
    failures += 0 if ok else 1
    print(f"  rows above header +1 day; rows below on header  "
          f"{'ok' if ok else 'FAILED'}")

    six_rows = "\n".join(
        f"    Supermercado\n    -R$ {amount},00\n    MERCADO {number}"
        for number, amount in enumerate(range(10, 16), 1))
    six_sample = f"Faturas\nDomingo, 13 de set\n{six_rows}\n"
    parsed = parse_screenshot(as_boxes(six_sample), reference_date=TODAY, today=TODAY)
    ok = len(parsed) == 6 and all(tx.occurred_on == "2026-09-13" for tx in parsed)
    failures += 0 if ok else 1
    print(f"  six purchases share their visible date  {'ok' if ok else 'FAILED'}")

    print("\ninstallment rollover")
    from app.commitments import Plan
    plan = Plan(id=1, description="Phone", bank="X", monthly_cents=10000,
                total=10, first_month="2026-01", month="2026-09")
    # January = 1, so September = 9 of 10, October = 10 of 10, November gone.
    cases = [
        ("2026-08", True, 8, False),
        ("2026-09", True, 9, False),
        ("2026-10", True, 10, True),    # last one, still on the bill
        ("2026-11", False, 11, False),  # finished, drops off
    ]
    for month, due, number, last in cases:
        plan.month = month
        ok = (plan.due_now, plan.number, plan.is_last) == (due, number, last)
        failures += 0 if ok else 1
        print(f"  {month}  {plan.number}/{plan.total}  "
              f"{'on bill' if plan.due_now else 'off bill':<8} "
              f"{'ok' if ok else 'FAILED'}")

    print("\nspending limit")
    from app.budget import Limit
    # R$ 300 from the 21st through the 30th is 10 days, R$ 30 a day.
    lim = Limit(limit_cents=30000, until="2026-09-30", start="2026-09-21",
                spent_cents=0, spent_today_cents=0, today="2026-09-21")
    ok = (lim.days_left, lim.per_day_cents) == (10, 3000)
    failures += 0 if ok else 1
    print(f"  300 over 10 days  {lim.per_day_cents/100:.2f}/day  "
          f"{'ok' if ok else 'FAILED'}")
    lim.spent_cents = 5000
    lim.spent_today_cents = 2000
    ok = lim.per_day_cents == 2500 and lim.left_today_cents == 500
    failures += 0 if ok else 1
    print(f"  after spending 50, 20 of it today  "
          f"{lim.per_day_cents/100:.2f}/day, {lim.left_today_cents/100:.2f} left today  "
          f"{'ok' if ok else 'FAILED'}")

    print("\nstatement cycles (cutoff 8)")
    cutoff = 8
    cases = [
        ("2026-11-08", "2026-11"),
        ("2026-11-09", "2026-12"),
        ("2026-12-08", "2026-12"),
        ("2026-12-09", "2027-01"),
    ]
    for occurred, expected_bill in cases:
        got = statement.statement_for_date(occurred, cutoff, bank="Itaú")
        ok = got == expected_bill
        failures += 0 if ok else 1
        print(f"  {occurred} -> {got}  {'ok' if ok else f'FAILED (wanted {expected_bill})'}")
    nov_start, nov_end = statement.statement_period("2026-12", cutoff, bank="Itaú")
    ok = (nov_start, nov_end) == ("2026-11-09", "2026-12-08")
    failures += 0 if ok else 1
    print(f"  2026-12 period {nov_start} .. {nov_end}  {'ok' if ok else 'FAILED'}")

    print("\nmerchant names")
    for raw, expected in NAME_CASES:
        got = canonical(raw)
        ok = got == expected
        failures += 0 if ok else 1
        status = "ok" if ok else f"FAILED (wanted {expected!r})"
        print(f"  {raw:<28} -> {got:<16} {status}")

    print("\ncategorization rules")
    category_cases = [
        ("Uber UBER TRIP HELP U", 1200, None, {}, "Transport"),
        ("DROGASIL 3392", 4500, None, {}, "Health"),
        ("Unknown Shop", 4500, "Groceries", {}, "Groceries"),
        ("Unknown Shop", 4500, "Groceries", {"unknown shop": "Travel"}, "Travel"),
        ("Unknown Merchant", -500, None, {}, categorize.PAYMENTS),
        ("Unknown Merchant", 500, None, {}, categorize.OTHER),
    ]
    for merchant, amount, hint, learned, expected in category_cases:
        got = categorize.categorize(merchant, amount, learned=learned, hint=hint)
        ok = got == expected
        failures += 0 if ok else 1
        print(f"  {merchant:<25} -> {got:<20} "
              f"{'ok' if ok else f'FAILED (wanted {expected})'}")

    from check_overview import run as run_overview_checks
    failures += run_overview_checks()

    print()
    if failures:
        print(f"{failures} check(s) failed")
        sys.exit(1)
    print("all checks passed")


if __name__ == "__main__":
    main()
