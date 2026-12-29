# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

One person managing their own personal and household finances on a local
machine, usually reviewing card and bank information on a laptop or phone-width
browser. Purchases mostly arrive as phone screenshots sent through the Telegram
bot; they are reviewed in the app before anything is saved. The secondary
audience is the developer or agent maintaining this local application.

## Product Purpose

Minhas Finanças is a local-first personal finance tracker for Brazilian cards
and bank statements. It turns screenshots and CSV files into a reviewed
spending ledger, follows each bank's real closing and due cycle, rolls
installments forward automatically, tracks subscriptions and fixed monthly
expenses, and summarizes the month through cards, tables and a money-flow
diagram. It also tracks holiday pay advances (**Férias**) and the normal
expenses paid from that money.

Success means the numbers match the source statements, the next bill and next
month are easy to understand, and financial data stays on the user's own
machine without an account or third-party finance service.

## Positioning

A personal desktop-and-phone-width finance desk built around actual card
statement cycles and a Telegram-first screenshot workflow, not a generic
budgeting template. Data lives in local SQLite; the interface is fully pt-BR
while stored category/status values and CSV headers stay in their stable
English form for round-tripping. The same product ships three switchable
visual themes, including a deliberately preserved Windows 98 theme alongside
the modern Calm and retro Pixel themes.

## Operating Context

- Runs locally at `http://127.0.0.1:8000` through `bin/finance` (FastAPI,
  server-rendered Jinja, SQLite, plain CSS/JavaScript).
- Screenshots arrive by the Telegram bot and wait for approval in
  **Histórico de importações**. Local screenshot upload and CSV import live as
  secondary tools under **Configurações → Recursos secundários**.
- Primary navigation: **Resumo**, **Visão geral**, **Gastos**, **Parcelas**,
  **Assinaturas**, **Despesas fixas**, **Histórico de importações**,
  **Configurações**.
- Settings controls theme, monthly salary/savings and one-off **Outras rendas**
  entries for the overview, active upload templates, banks with closing/due
  days, learned category rules, and secondary resources (Férias, Importar
  capturas, Importar CSV).
- The default card is C6; Itaú expenses are folded below C6 rows on the building
  bill. Other active cards include Inter, Mercado Pago and PicPay.
- Checks run with `bin/finance check` against temporary databases. Personal
  `data/` and `.env` files are never committed.

## Capabilities and Constraints

- Screenshot ingestion with OCR and parsers for Wallet, bank lists, C6, Itaú and
  Inter; duplicate detection and pending approval batches; CSV export/import.
- Spending totals and category breakdowns; bank-specific statement cycles;
  bill reminders and paid-state tracking. **Gastos** filters by **Fatura
  aberta** / **Todo o período** presets or a month-range selection whose month
  menus only list months present in the data (legacy statement links still
  resolve), and bank/category/Férias filter options come only from the data in
  that window. Categories are clickable tag filters inside the filter panel
  (no separate category breakdown table); selecting one updates the list and
  totals. Applying filters refreshes only the results region via fetch/History
  API instead of reloading the page; CSV export follows the active range and
  filters.
- Installment plans anchored by first month and total installments; linked
  current charges are not double-counted. Subscriptions and fixed expenses are
  tracked monthly; fixed payments reset each month.
- **Férias** is a cap/label on normal expenses, not a category. Assigned
  expenses still count normally in categories and monthly totals; only
  income/monthly totals are never altered by Férias.
- **Visão geral** combines the four-part Summary calculation with a Sankey-style
  money flow (`Renda → Despesas + Sobra do mês` and component/category
  branches); without configured income it begins at the month total. Income for
  a month includes the recurring monthly salary, one-off **Outras rendas**
  entries (e.g. PLR, 13º, bonus) dated to that month, and Férias advances whose
  start date falls in that month.
- **Optional read-only mobile PWA:** the Mac publishes a self-contained snapshot
  to the existing Cloudflare Worker; the phone opens it at the Worker URL behind
  `MOBILE_PASSWORD` and a signed session cookie. It covers Resumo, Gastos,
  Parcelas, Assinaturas and Despesas fixas with the active theme, search,
  category filters and offline cache. It has no write actions and never carries
  income or savings; the SQLite database and screenshots stay local.
- Money is stored as integer cents; dates are ISO strings. Display is pt-BR;
  stored category/status values stay English and translate at display time;
  CSV headers/format remain English for round-tripping.
- Themes: **Calm** (default), **Pixel**, **Windows 98**. Theme choice is stored
  in `settings`; the Windows 98 look is intentionally preserved.
- No user accounts, cloud database, dark mode or external analytics. Optional
  Telegram summary, bot and Cloudflare Worker integrations (including the
  read-only mobile PWA) only activate with the user's local configuration.
  Financial information is informational, not professional advice.

## Terminology

- **Fatura / bill:** a card statement named by its due month; each bank has its
  own closing and due days.
- **Parcela / installment:** one charge of an installment plan anchored to a
  first month and total count.
- **Assinatura / subscription:** recurring monthly services, grouped by bank.
- **Despesa fixa / fixed expense:** monthly bills with per-month paid checks.
- **Férias:** vacation pay received in advance, with an amount and a date
  period; expenses marked with it remain ordinary expenses.
- **Recursos secundários:** occasional tools (Férias, Importar capturas,
  Importar CSV) kept in Settings rather than the main menu.

## Brand Commitments

- Product name: **Minhas Finanças**; descriptor: **Gerenciador de finanças
  pessoais**. Voice is direct, calm, practical and in Brazilian Portuguese.
- Three selectable visual identities are a binding product decision:
  - **Calm** — the default; based on a calm/soft interface study with the
    approved **Terracota, Off White, Verde, Coral, Terra** color board.
  - **Pixel** — a retro paper-grid product styleguide with hard borders,
    bracket controls and lime accent.
  - **Windows 98** — the original classic window chrome, kept as a selectable
    theme rather than replaced.
- The money-flow diagram is based on a Sankey-style flow reference approved by
  the user.
- Do not invent balances, transactions, testimonials, pricing or product
  claims.

## Evidence on Hand

- Product and operational documentation: `README.md`, `docs/FERIAS.md`,
  `docs/TELEGRAM.md`, `docs/BANKS.md`, `docs/conventions.md`,
  `docs/CATEGORY_RULES_GUIDE.md`.
- Working application code, templates, CSS themes, parsers, database layer and
  executable checks under `app/`, `tools/` and `bin/finance`.
- Real personal financial data is not committed. There are no customer
  testimonials, studies or external benchmarks to cite.

## Product Principles

1. **Trust the numbers.** Every total must trace back to the source statement;
   linked installments, subscriptions, refunds and bill cycles must never
   double-count or silently drift.
2. **Local and private by default.** The app works on the user's machine with
   no account; network integrations are optional and explicit.
3. **Phone-to-ledger speed.** Capture via Telegram should create a reviewable
   batch with as little friction as possible; review and correction must stay
   clear.
4. **Clarity over decoration.** Primary tasks, current state, and next bill
   should be obvious at a glance; hide occasional tools instead of crowding the
   main flow.
5. **One product, three skins.** Every theme preserves the same structure,
   copy, controls and behavior; visual language changes, functionality does
   not.
6. **Verify before release.** Run the full check suite, exercise UI interactions
   in a browser, and restart/verify the live app before calling work done.

## Accessibility & Inclusion

- Interface language is pt-BR; dates, money and labels follow Brazilian
  conventions.
- Target WCAG 2.1 AA: verified contrast for text and controls, visible keyboard
  focus rings, labelled form controls, semantic switches with `aria-checked`,
  and reduced-motion support.
- Prose is kept at a readable measure (~62–78ch); wide financial tables scroll
  horizontally inside their own container so phone-width pages do not scroll
  sideways (checked at 390px).
- Important state is conveyed with text and labels as well as color.
