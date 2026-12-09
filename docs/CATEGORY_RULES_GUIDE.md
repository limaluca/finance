# Using category rules

Category rules tell the app which category to use when an imported expense's merchant name contains text you choose. They are managed in **Settings → Category rules**.

## Add a rule

1. Open **Settings** and scroll to **Category rules**.
2. Expand **Add a category rule**.
3. Enter a distinctive part of the merchant name and choose a category.
4. Select **Add rule**.

For example, a rule with merchant text `sesc turismo` and category `Entertainment` will match a merchant such as `SESC TURISMO SAO PAULO`.

## What matches

The app lowercases merchant text, removes accents, converts punctuation to spaces, and collapses repeated spaces before matching. A rule matches when its normalized text appears anywhere in the normalized merchant name. Use at least three characters and choose text specific enough to identify the merchant.

If multiple saved rules match, the longest matching rule wins. For example, `sesc` and `sesc turismo` can both exist; `sesc turismo` takes priority when both match.

## When a rule takes effect

Rules are applied when the app categorizes an expense during a future import. They do not retroactively change expenses already saved. To correct an existing expense, edit its category directly. When you correct a category in import review or edit a saved expense, the app can learn a merchant rule from that correction; the learned rule then applies to future matching imports.

Negative amounts are categorized as **Payments & Refunds** before merchant rules are checked. A category supplied by a source such as a bank statement is used only when no saved merchant rule matches. Saved merchant rules take priority over source hints and built-in keyword categorization.

## Edit or remove a rule

In **Settings → Category rules**, expand the rule. Change its merchant text or category and select **Save rule**. Select **Delete rule** to remove it. Removing a rule affects future categorization; it does not change previously saved expense categories.

## Tips

- Prefer stable merchant wording over a full transaction description that may vary each time.
- Avoid broad text such as `store` or `market`, since it may match unrelated merchants.
- Check the merchant spelling shown in expense review. OCR may misread names; matching uses the merchant text the parser produced.
- If two merchants share a short name, create a longer, more specific rule for the one that needs a different category.
