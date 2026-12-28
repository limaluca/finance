"""App-wide visual themes.

The active theme lives in the existing `settings` table, so it survives
restarts without a schema change. The stylesheet structure is shared; only the
selected theme file is added after `style.css` in the page head.
"""

from . import config, db

SETTING_KEY = "app_theme"

THEMES = (
    {
        "id": "calm",
        "label": "Calm",
        "description": "Claro e suave: cartões arredondados, sombras leves e a paleta terracota, verde e areia.",
        "swatches": ("#EDE9E4", "#93A192", "#A95332", "#B0835F", "#5D331E"),
    },
    {
        "id": "pixel",
        "label": "Pixel",
        "description": "Retrô de papel: tipografia técnica, bordas duras, botões entre colchetes e destaque verde-limão.",
        "swatches": ("#F3F0E6", "#CCCCCC", "#00FF00", "#333333"),
    },
    {
        "id": "win2001",
        "label": "Windows 98",
        "description": "O visual clássico do app: janela cinza, barras azuis e bordas em relevo.",
        "swatches": ("#008080", "#C0C0C0", "#000080", "#FFFF00"),
    },
)
THEME_IDS = tuple(item["id"] for item in THEMES)
DEFAULT_THEME = "calm"


def normalize_theme(value: str | None) -> str:
    """Returns a known theme id, falling back to the configured default."""
    key = (value or "").strip().lower()
    if key in THEME_IDS:
        return key
    configured = (getattr(config, "DEFAULT_APP_THEME", "") or "").strip().lower()
    return configured if configured in THEME_IDS else DEFAULT_THEME


def current_theme() -> str:
    return normalize_theme(db.get_setting(SETTING_KEY))


def save_theme(value: str | None) -> str | None:
    key = (value or "").strip().lower()
    if key not in THEME_IDS:
        return None
    db.set_setting(SETTING_KEY, key)
    return key


def theme_choices(current: str | None = None) -> list[dict]:
    active = current_theme() if current is None else normalize_theme(current)
    return [{**item, "active": item["id"] == active} for item in THEMES]


def theme_stylesheet(theme: str | None = None) -> str | None:
    """The extra stylesheet for a theme; Windows 98 uses style.css defaults."""
    key = normalize_theme(theme)
    return None if key == "win2001" else f"themes/{key}.css"
