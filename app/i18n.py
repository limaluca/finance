"""Portuguese labels for values the app shows but does not store.

Categories, statuses and months are kept in the database in their original
form, so rules and history keep working. These functions only change what is
displayed.
"""

MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho",
          "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
MONTHS_SHORT = ("jan", "fev", "mar", "abr", "mai", "jun",
                "jul", "ago", "set", "out", "nov", "dez")
WEEKDAYS_SHORT = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
WEEKDAYS_LONG = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
                 "sexta-feira", "sábado", "domingo")

CATEGORIES = {
    "Food & Dining": "Alimentação",
    "Groceries": "Supermercado",
    "Transport": "Transporte",
    "Travel": "Viagem",
    "Shopping": "Compras",
    "Entertainment": "Lazer",
    "Subscriptions": "Assinaturas",
    "Health": "Saúde",
    "Bills & Utilities": "Contas e serviços",
    "Home": "Casa",
    "Education": "Educação",
    "Pets": "Pets",
    "Fees & Interest": "Tarifas e juros",
    "Payments & Refunds": "Pagamentos e estornos",
    "Other": "Outros",
}

STATUSES = {
    "pending": "pendente",
    "saved": "salva",
    "discarded": "descartada",
}

DUPLICATE_KINDS = {
    "exact": "já existe",
    "likely": "parecido",
}


def month_name(number: int) -> str:
    return MONTHS[number - 1]


def month_short(number: int) -> str:
    return MONTHS_SHORT[number - 1]


def category_label(name: str | None) -> str:
    if not name:
        return ""
    return CATEGORIES.get(name, name)


def status_label(value: str | None) -> str:
    if not value:
        return ""
    return STATUSES.get(value, value)


def duplicate_label(value: str | None) -> str:
    return DUPLICATE_KINDS.get(value or "", value or "")


def duplicate_note(note: str | None) -> str:
    """Old pending batches stored duplicate notes in English; show them in Portuguese."""
    import re

    if not note:
        return ""
    if note.startswith("Same purchase already in the system"):
        return "Mesma compra, já está no sistema"
    if note.startswith("Same purchase already in this upload batch"):
        return "Mesma compra, já está neste lote"
    match = re.match(r"Looks like \u201c(.+?)\u201d already in (the system|this upload batch)", note)
    if match:
        where = "no sistema" if match.group(2) == "the system" else "neste lote"
        return f"Parece com \u201c{match.group(1)}\u201d, já está {where}"
    return note
