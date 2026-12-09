"""HTTPS helpers.

A python.org macOS build ships without a CA bundle until you run
`Install Certificates.command`, so every HTTPS call fails with
"certificate verify failed". Bundling `certifi` makes the app work on a fresh
machine without touching the system Python.

`TELEGRAM_CA_BUNDLE` can point at a custom PEM (for example a company proxy CA).
"""

import os
import ssl


def _ca_bundle() -> str | None:
    override = os.environ.get("TELEGRAM_CA_BUNDLE", "").strip()
    if override:
        return override
    try:
        import certifi
    except ImportError:
        return None
    path = certifi.where()
    return path if os.path.exists(path) else None


def ssl_context() -> ssl.SSLContext:
    """A verifying context that works with or without certifi installed."""
    bundle = _ca_bundle()
    if bundle:
        return ssl.create_default_context(cafile=bundle)
    # Last resort: the interpreter's own defaults. On a python.org build with
    # no certificates this still fails, which the Telegram error explains.
    return ssl.create_default_context()
