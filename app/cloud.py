"""Upload the last summary to the always-on Cloudflare Worker.

The Worker answers `/resumo`, `/grafico`, `/parcelas` and `/fatura` from this
snapshot, so the Mac can be asleep. Only numbers and Telegram's `file_id` for
the card travel — no database, no screenshots, no merchant list.

Without `WORKER_URL` and `WORKER_TOKEN` in the environment this module is inert,
which keeps the app local-first by default.
"""

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone

from . import config, net

MOBILE_MAX_BODY = 900000


class CloudError(RuntimeError):
    """The snapshot could not be delivered."""


def configured() -> bool:
    return bool(config.WORKER_URL and config.WORKER_TOKEN)


def build_payload(view: dict, photo_file_id: str | None = None,
                  generated_at: datetime | None = None) -> dict:
    """The compact, bot-readable version of `reporting.month_view`."""
    from . import cardstyles

    parts = view["components"]
    return {
        "version": 1,
        "generated_at": (generated_at or datetime.now()).isoformat(timespec="seconds"),
        "month": view["month"],
        "month_label": cardstyles._month_label(view),
        "total_cents": parts["monthly_total"],
        "percent": cardstyles._pct(view),
        "pending_cents": view.get("installments_pending_cents", 0),
        "cards": [
            {
                "bank": card["bank"],
                "total_cents": card["total_cents"],
                "count": card["count"],
                "subscriptions_cents": card.get("subscriptions_cents", 0),
            }
            for card in cardstyles._banks(view)
        ],
        "composition": [
            {"label": label, "cents": cents}
            for label, cents in cardstyles._composition(view)
        ],
        "months": [
            {
                "month": row["month"],
                "cents": row["cents"],
                "pending_cents": row.get("pending_cents", 0),
            }
            for row in view.get("installment_months", [])
        ],
        "freshness": cardstyles._freshness(view),
        "photo_file_id": photo_file_id or "",
    }


def upload(view: dict, photo_file_id: str | None = None,
           timeout: float = 15.0, transport=None) -> dict:
    """POST the snapshot to `${WORKER_URL}/publish`.

    `transport` is for tests: a function taking (url, headers, body) instead of
    doing a real request.
    """
    if not configured():
        return {"uploaded": False, "reason": "not configured"}
    if not config.WORKER_TOKEN:
        raise CloudError("WORKER_TOKEN is empty")

    payload = build_payload(view, photo_file_id)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    url = f"{config.WORKER_URL}/publish"
    headers = {
        "Authorization": f"Bearer {config.WORKER_TOKEN}",
        "Content-Type": "application/json",
        "User-Agent": "finance-local/1",
    }
    if transport is not None:
        transport(url, headers, body)
        return {"uploaded": True, "bytes": len(body)}

    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout,
                                    context=net.ssl_context()) as response:
            detail = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise CloudError(f"worker rejected the snapshot (HTTP {exc.code}): "
                         f"{detail[:200]}") from None
    except urllib.error.URLError as exc:
        raise CloudError(f"could not reach the worker: {exc.reason}") from None
    return {"uploaded": True, "bytes": len(body), "response": detail[:200]}


def build_mobile_payload(month: str | None = None, theme: str | None = None,
                         now: datetime | None = None) -> dict:
    """Build the self-contained read-only mobile page for the Worker."""
    from . import mobile

    return {
        "version": 2,
        "generated_at": (now or datetime.now(timezone.utc))
        .isoformat(timespec="seconds"),
        "html": mobile.render_mobile(month=month, theme=theme, now=now),
    }


def upload_mobile(transport=None, timeout: float = 10.0,
                  month: str | None = None, theme: str | None = None,
                  now: datetime | None = None) -> dict:
    """POST the mobile page to `${WORKER_URL}/publish/mobile`."""
    if not configured():
        return {"uploaded": False, "reason": "not configured"}
    payload = build_mobile_payload(month=month, theme=theme, now=now)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(body) > MOBILE_MAX_BODY:
        raise CloudError(
            f"mobile snapshot is {len(body)} bytes, over the {MOBILE_MAX_BODY} limit")
    url = f"{config.WORKER_URL}/publish/mobile"
    headers = {
        "Authorization": f"Bearer {config.WORKER_TOKEN}",
        "Content-Type": "application/json",
        "User-Agent": "finance-local/1",
    }
    if transport is not None:
        transport(url, headers, body)
        return {"uploaded": True, "bytes": len(body),
                "html_bytes": len(payload["html"].encode("utf-8"))}

    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout,
                                    context=net.ssl_context()) as response:
            detail = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise CloudError(f"worker rejected the mobile snapshot (HTTP {exc.code}): "
                         f"{detail[:200]}") from None
    except urllib.error.URLError as exc:
        raise CloudError(f"could not reach the worker: {exc.reason}") from None
    return {"uploaded": True, "bytes": len(body),
            "html_bytes": len(payload["html"].encode("utf-8")),
            "response": detail[:200]}


def sync_mobile_best_effort() -> dict:
    """Refresh the mobile copy after a local change without failing the action."""
    if not configured():
        return {"uploaded": False, "reason": "not configured"}
    try:
        return upload_mobile()
    except Exception as exc:  # noqa: BLE001 - local data is already saved
        print(f"mobile snapshot upload skipped ({exc})")
        return {"uploaded": False, "reason": str(exc)}
