---
name: Minhas Finanças
description: Local-first personal finance interface with three switchable visual themes.
colors:
  primary: "#A95332"
  primary-deep: "#8E4227"
  terra: "#5D331E"
  off-white: "#EDE9E4"
  surface: "#FAF7F3"
  panel: "#FBF8F4"
  input-bg: "#FFFDFB"
  sage: "#93A192"
  coral: "#B0835F"
  ink: "#3A2A21"
  heading: "#4A2A1B"
  muted: "#756354"
  border: "#E1D8CE"
  positive: "#4F7A5C"
  danger: "#A53A25"
  pixel-paper: "#F3F0E6"
  pixel-ink: "#1A1A1A"
  pixel-lime: "#C8FF5A"
  win98-teal: "#008080"
  win98-navy: "#000080"
  win98-face: "#C0C0C0"
typography:
  display:
    fontFamily: "Inter, Avenir Next, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "27px"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  headline:
    fontFamily: "Inter, Avenir Next, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "22px"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.035em"
  title:
    fontFamily: "Inter, Avenir Next, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "18px"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.01em"
  body:
    fontFamily: "Inter, Avenir Next, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.45
  label:
    fontFamily: "Inter, Avenir Next, Segoe UI, Helvetica Neue, Arial, sans-serif"
    fontSize: "11px"
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: "0.05em"
  pixel-mono:
    fontFamily: "SFMono-Regular, Menlo, Cascadia Mono, Courier New, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.45
  win-body:
    fontFamily: "Tahoma, Verdana, MS Sans Serif, Geneva, sans-serif"
    fontSize: "11px"
    fontWeight: 400
    lineHeight: 1.2
rounded:
  none: "0px"
  sm: "6px"
  md: "12px"
  lg: "16px"
  xl: "18px"
  window: "24px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  page: "22px 16px"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.panel}"
    rounded: "{rounded.pill}"
    padding: "8px 15px"
  button-primary-hover:
    backgroundColor: "{colors.primary-deep}"
    textColor: "{colors.panel}"
    rounded: "{rounded.pill}"
    padding: "8px 15px"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.primary-deep}"
    rounded: "{rounded.pill}"
    padding: "8px 15px"
  button-danger:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.danger}"
    rounded: "{rounded.pill}"
    padding: "8px 15px"
  input:
    backgroundColor: "{colors.input-bg}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "8px 10px"
  nav-pill-active:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.panel}"
    rounded: "{rounded.pill}"
    padding: "6px 11px"
  card:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.heading}"
    rounded: "{rounded.xl}"
    padding: "14px 16px"
  badge:
    backgroundColor: "#EFE5DB"
    textColor: "#5D3A28"
    rounded: "{rounded.pill}"
    padding: "1px 6px"
---

# Design System: Minhas Finanças

## Overview

**Creative North Star: "The Well-Kept Ledger"**
A calm desk ledger with warm paper surfaces, terracotta ink, sage progress marks and clear tabbed sections. It feels like a well-organized personal accounting notebook translated into a modern web app — precise numbers, soft grouping, nothing shouting for attention. Occasional tools stay folded behind clear labels; the main flow stays quiet and scannable.

The product ships three complete visual worlds over the same structure. **Calm** is the default and realizes the North Star with self-hosted Inter, rounded surfaces and terracotta/sage color roles. **Pixel** reinterprets the same ledger as a retro paper-grid terminal: monospace type, square corners, bracket action buttons and lime selection marks. **Windows 98** preserves the original classic desktop window look with teal background, beveled gray chrome and navy title bars. Themes change tokens, typography and component treatment — never information architecture, copy or behavior.

**Key Characteristics:**
- Warm off-white and paper surfaces with terracotta as the primary action color.
- Calm's soft rounded panels and ambient shadows; Pixel's hard 1–2px borders and offset shadows; Windows 98's beveled classic chrome.
- Self-hosted Inter for Calm, system monospace for Pixel, Tahoma/system sans for Windows 98.
- Dense financial tables with aligned numeric columns, clear section headings and horizontal scroll containment on small screens.
- Status color, icon and text working together: sage for positive/progress, terracotta for active/primary, coral/red for warnings and destructive actions.
- No bottom status bar or global footer; secondary tools live in Configurações → Recursos secundários.

## Colors

A warm terracotta-and-paper palette anchored by off-white and grounded by deep terra brown. Success/progress uses muted sage; warnings shift toward coral and red. Alternate themes keep their own committed palettes rather than tinting Calm.

### Primary
- **Terracota** (#A95332): primary buttons, active navigation pill/table header, focus rings, key values and branding mark in Calm.
- **Terracota Deep** (#8E4227): primary button hover/active, darker accents.
- **Terra** (#5D331E): headings, table headers, dark body text, deep hover states.

### Secondary
- **Verde** (#93A192): progress fills, completed states, selected checkboxes, toggles and the money-flow income/saved branch family.
- **Coral** (#B0835F): warm secondary accent in category/flow tints and decorative swatches; never used for status text without contrast verification.
- **Sage Positive** (#4F7A5C): paid/positive monetary text and success states.

### Neutral
- **Off White** (#EDE9E4): page background behind the main window.
- **Surface** (#FAF7F3): main window/shell background.
- **Panel** (#FBF8F4): cards, fieldsets and table surfaces.
- **Input** (#FFFDFB): form field background.
- **Ink** (#3A2A21): body text.
- **Heading** (#4A2A1B): headings and card titles.
- **Muted** (#756354): secondary labels, metadata and subdued icons (≥4.5:1 on panel/surface).
- **Border** (#E1D8CE): soft 1px panel outlines, dividers and table cell separators.
- **Danger** (#A53A25): errors, destructive actions, negative financial values.
- **Warning surfaces:** warm cream/coral tints (`#FBF1E2`, `#F7D2BD`) for notices and badges.

### Theme Variants
- **Pixel:** paper `#F3F0E6`, ink `#1A1A1A`, lime `#C8FF5A`, border `#CCCCCC`; page uses a deliberate paper-grid line background.
- **Windows 98:** desktop teal `#008080`, window face `#C0C0C0`, navy-to-blue title bar `#000080 → #1084D0`, classic yellow badge `#FFFF00`.

**The Warm Paper Rule.** Calm stays on the approved warm off-white/terracotta/sage palette; do not replace it with cold grays, purple gradients, glassmorphism or neon.

**The Three Skins Rule.** Every color change must work in all three themes through tokens/theme overrides; never fork a page into a theme-specific layout or behavior.

## Typography

**Display / Body / Label-Mono Fonts:** Calm uses self-hosted **Inter** (`app/static/fonts/inter-latin*.woff2`, variable 100–900) with system sans fallback. Pixel uses the system monospace stack (`SFMono-Regular, Menlo, Cascadia Mono, Courier New`). Windows 98 uses `Tahoma, Verdana, MS Sans Serif, Geneva, sans-serif`. No external font CDN is loaded.

Calm headings use tight tracking and decisive weight; body text is 13px with generous 1.45 line-height. Labels are small but legible (11px minimum), uppercase with slight tracking. Money values and tabular data use `font-variant-numeric: tabular-nums`. Headings use `text-wrap: balance`; paragraphs and list items use `text-wrap: pretty`. Prose lines and list items are capped at 62–78ch for a comfortable measure.

### Hierarchy
- **Display** (Calm h1: 27px, 700, 1.15, -0.02em; Pixel h1: 23px uppercase mono): page titles and main section banners.
- **Headline** (22px, 700, -0.035em): app brand name "Minhas Finanças".
- **Title** (h2 18px/600; subsection 14px/600; Pixel h2 14px uppercase; Win98 h1 15px/h2 12px): section and card headings.
- **Body** (13px/400/1.45 Calm; 12px mono Pixel; 11px Tahoma Win98): tables, forms, explanatory copy; hint text is 12px Calm / 11px Pixel.
- **Label** (11px/600, uppercase, 0.05em): table headers, card labels, badges, chips, metadata and field captions.
- **Numeric/Data:** tabular numerals; right-aligned `num` columns; money formatting in pt-BR (`R$ 1.234,56`).

**The Quiet Hierarchy Rule.** Hierarchy comes from weight, size, spacing and tone rather than all-caps shouting everywhere; uppercase is reserved for labels/table headers/section metadata.

**The Self-Hosted Inter Rule.** Calm uses the bundled variable Inter files with `font-display: swap`; do not add remote font requests or substitute a different display face without updating this system.

## Layout

- **Page shell:** `.window` is centered with max-width 1120px (Calm), 1080px (Pixel) or 1000px (Windows 98). Calm page padding is 22px 16px, window padding 18px, content padding 20px 4px 8px.
- **Header/navigation:** brand block (mark + Minhas Finanças + subtitle) and current section chip sit inside the titlebar; primary navigation is a wrapping icon + label menubar below. Navigation oddities are removed: Férias, Importar capturas and Importar CSV are secondary tools inside Configurações, not main menu entries.
- **Content rhythm:** sections are grouped as fieldsets or `.overview-section` panels with 18px rounded corners (Calm), vertical rhythm based on a 4px base (4/6/8/10/12/14/16/18/20/22px). Headings have more space above than below (h2 margin 14px 0 6px; fieldset padding 16px 18px).
- **Cards:** summary cards use flex/grid with 8–12px gaps; Calm `summary-card-row` uses 1.05fr / 1.45fr / three equal columns so the main bank card is wider; wraps to 2 columns at ≤760px.
- **Tables:** `table.grid` is full-width inside `.table-scroll` wrappers (`.table-scroll { max-width: 100%; overflow-x: auto; }`) so narrow viewports scroll tables internally without page-level horizontal overflow. Numeric columns use tabular numerals and right alignment.
- **Breakpoints:** primary mobile breakpoint at `max-width: 760px`: page padding shrinks, titlebar wraps, nav/menu compacts, summary cards and overview bars reflow, overview bar values move below their bar.
- **Overview money flow:** server-rendered SVG viewBox (960px coordinate system) inside a min-width 700px horizontally scrollable container; cards/timeline panels below stay full width.
- **Prose measure:** page/section paragraphs, hints and list items cap around 62–78ch for readability. No global status bar or footer at the bottom of the window.

## Elevation & Depth

Depth is theme-native. Calm uses soft ambient shadows with offset and blur; Pixel uses deliberately hard offset shadows tied to its retro paper style; Windows 98 uses beveled borders instead of blur.

**Shadow Vocabulary:**
- `--window-shadow` Calm: `0 18px 45px rgba(93, 51, 30, 0.10)` — main application window.
- `--card-shadow` Calm: `0 5px 16px rgba(93, 51, 30, 0.06)` — cards/panels; hover raises to `0 8px 22px rgba(93, 51, 30, 0.09)`.
- `--button-shadow` Calm: `0 2px 5px rgba(93, 51, 30, 0.16)`.
- Dialog/popover (Calm): `0 14px 38px rgba(58, 42, 33, 0.18)`; duplicate dialog `0 24px 60px rgba(58, 42, 33, 0.28)`.
- Pixel card shadow: `3px 3px 0 #1A1A1A`; buttons `2px 2px 0 #1A1A1A`; window `6px 6px 0 rgba(26, 26, 26, 0.18)`.
- Windows 98: `2px outset #dfdfdf` / `2px inset #808080` / `2px groove #dfdfdf`.

**The Theme-Native Depth Rule.** Soft shadows stay in Calm; hard offset shadows stay in Pixel; Windows 98 uses bevels. Never mix another theme's depth language into a skin.

## Shapes

- **Calm:** soft rounded rectangles — inputs 12px, cards/tables/fieldsets 16–18px, window 24px, floating panels 12–14px, pills/switches 999px. Borders are 1px warm neutrals (`#E1D8CE`/`#D8CEC2`), never thick black outlines.
- **Pixel:** square corners (`0px` radius), 1px solid `#1A1A1A` borders, hard offset shadows; buttons and row actions read as bracketed `[ action ]` controls.
- **Windows 98:** square corners, beveled 2px borders (`outset`, `inset`, `groove`), classic window chrome, checkboxes as native squares and status meters as segmented troughs.
- **Icons:** authored inline SVG, 1.8px stroke, 13–22px sizes, `currentColor`; never emoji as iconography.
- **Badges/chips:** pill-shaped in Calm, square bordered tags in Pixel, classic yellow flags in Win98.

## Components

- **Buttons** — Calm primary buttons are terracotta pills with off-white text, 8px 15px padding, soft shadow, hover to `#8E4227`; secondary buttons are transparent with warm border and terra text; destructive buttons use danger text/border; row actions are compact outlined pills (11px text) rather than underlined text. Pixel buttons use hard-bordered rectangular controls with lime fill/offset shadow and `[ label ]` row actions. Windows 98 keeps beveled gray buttons/classic links. All buttons have visible `:focus-visible` rings and disabled opacity.
- **Form inputs and selects** — Calm uses `#FFFDFB` fields, 1px border, 12px radius, 8px 10px padding; focus changes border to terracotta with a soft 3px ring (`rgba(169,83,50,.14)`). Pixel inputs are square, 1px black, terminal mono, focus lime ring. Windows 98 uses inset white fields.
- **Switches and checkboxes** — binary statuses (fixed expense paid, subscription flag, confirm subscription toggle, installment finished filter, upload templates) use switch controls: Calm pill track with sliding knob; Pixel square track/knob; Windows 98 native checkbox/classic tick glyph. Multi-select table rows use custom square checkboxes (sage check in Calm, lime in Pixel, native in Win98). Hidden checkboxes stay hidden with explicit `[hidden]` handling. Fixed expense switches expose `role="switch"` and `aria-checked`.
- **Navigation and steppers** — icon + label nav links wrap inside a soft panel (Calm active = terracotta pill, Pixel active = black tab with lime shadow, Win98 = depressed classic menu cell). Month steppers use pill buttons with a filled current-month pill in Calm, boxed controls in Pixel and classic links in Win98. Secondary pages include a clear `← Voltar …` button at the top.
- **Cards** — Calm cards are `#FBF8F4` with 1px warm border, 18px radius, soft shadow, label 11px uppercase muted, value 20–22px bold heading color; the `.card.big` highlight is terracotta with off-white text. Long currency values stay unbroken; mobile cards wrap labels and keep values readable.
- **Tables** — header is deep terra with off-white uppercase 11px labels (Calm), black with paper text (Pixel), navy with white beveled cells (Win98). Numeric headers (`th.num`) right-align with their right-aligned values across every theme. Calm rows have subtle warm zebra `#F7F2ED` and hover `#F0E8DF`, 8px 11px cell padding. Wide tables live in `.table-scroll`; action cells right-align compact row actions; sorting headings are clickable and marked with arrow/sorted state.
- **Notices, guides and alerts** — rounded tinted panels with a leading inline SVG status icon and a readable 62ch copy measure: sage-tinted notice for OK, warm cream for warnings, coral/red tints for errors. Page-level instructions sit in a bordered `.page-guide` panel with an info icon and optional structured lists (such as bank cycles); fieldset-level helper copy uses `.section-note` with a small info icon and no nested card. Alerts use a bold title line above body copy. Pixel uses square bordered boxes; Windows 98 uses beveled classic message panels.
- **Badges and chips** — status/labels use compact pills (11px) in Calm, square tags in Pixel, classic uppercase flags in Win98. Used for subscriptions, installments, Férias, duplicate/warning states, ending-plan month chips and category chips.
- **Disclosures and panels** — form/details sections use pill summary controls with rotating chevron in Calm and bordered summary boxes in Pixel; category rules are collapsed by default inside **Configurações → Regras de categoria → Regras aprendidas (N)**, showing a clean table of pattern/category/hits with inline edit popover and delete action.
- **Money flow** — `Fluxo do mês` section renders an accessible inline SVG Sankey with Renda → Despesas + Sobra do mês → category/component branches. Nodes and ribbons use theme tokens; branches fold after six into "Outros (cartão)", overspending shows an alert instead of negative ribbons, and a `<details>` table provides a text equivalent.
- **Secondary resource cards** — Configurações → Recursos secundários uses rounded cards with inline SVG icon, bold title, short description and arrow; links to Férias, Importar capturas and Importar CSV.
- **Filter panels** — Gastos, Parcelas and Assinaturas share one filter panel pattern: aligned section headings (`Período`, `Categoria`, `Filtros adicionais` / `Banco`, `Mostrar`) with subtle dividers, uniform circular-check pill chips for selectable options, and field captions stacked above consistently sized controls. Gastos preset pills (`Fatura aberta`, `Todo o período`) and month selectors (`Mês inicial` / `Mês final`) only list months present in the data; category tags (including `Todas`) filter in place, and bank/Férias options come from the chosen window. Parcelas uses bank chips plus a `Planos concluídos` switch; Assinaturas uses bank chips. Gastos filter changes swap the `#dashboard-content` region in place via fetch/history without a full page reload.
- **Income composition** — When extra incomes or Férias advances exist in the selected month, Visão geral expands a compact Origem/Valor table under the income cards, with type badges and a total row. Configurações → Outras rendas manages one-off entries in the same table/row-action language.
- **Theme picker** — three preview tiles with palette swatches, label and description; active tile gets terracotta border/ring in Calm or heavy border in Pixel; selection persists through `settings.app_theme`.
- **Read-only mobile PWA** — a 540px-centered touch-first shell with a sticky brand bar, freshness line, logout icon, ledger-style summary rows (no hero-metric template), section lists, search field, horizontally scrollable check-chip filters, and a fixed five-tab bottom bar (Resumo, Gastos, Parcelas, Assinaturas, Fixas). It reuses the active Calm/Pixel/Windows 98 theme tokens, embeds Inter for Calm, and falls back to stacked panels when JavaScript is unavailable. The Worker serves the same view behind a password login and offline service worker.

## Do's and Don'ts

### Do:
- **Do** use semantic `var(--token)` colors/radii/shadows; keep Calm, Pixel and Windows 98 functional after every UI change.
- **Do** keep text at readable sizes (≥11px labels, 12px hints in Calm) and verify WCAG AA contrast with real computed values.
- **Do** use tabular numerals for money and keep amounts unbroken on desktop cards.
- **Do** wrap wide tables in `.table-scroll` and verify 390px pages have no page-level horizontal overflow.
- **Do** keep actions as clear buttons/pills/switches instead of plain clickable text, especially row actions and binary settings.
- **Do** keep occasional tools (Férias, Importar capturas, Importar CSV) inside Settings → Recursos secundários and preserve clear back buttons on secondary/edit pages.
- **Do** keep user-facing copy pt-BR while stored categories/statuses and CSV headers remain English.
- **Do** preserve local-first behavior, no external font/CDN requests, and verify interactions in a browser before release.

### Don't:
- **Don't** replace the approved Calm palette, Inter face, Pixel paper-grid style or Windows 98 classic skin without an explicit redesign decision.
- **Don't** add unrequested menu items, bottom status bars or footers; keep the window focused on the task.
- **Don't** use generic AI visual tropes (purple gradients, glassmorphism, decorative neon) or emoji as icons.
- **Don't** treat Férias as a category or change monthly totals because of it.
- **Don't** double-count linked installment charges, invent balances/claims, or hardcode currency formatting outside the shared helpers.
- **Don't** hide broken overflow/contrast by disabling detector rules; only document deliberate exceptions (pinned palette/font/brief styles) in `.impeccable/config.json` with a reason.
