"""HTTPS helpers.

A python.org macOS build ships without a CA bundle until you run
`Install Certificates.command`, so every HTTPS call fails with
"certificate verify failed". Bundling `certifi` makes the app work on a fresh
machine without touching the system Python.

`TELEGRAM_CA_BUNDLE` can point at a custom PEM (for example a company proxy CA).
"""

import os
import socket
import ssl

# Some Macs advertise IPv6 but cannot route it; urllib then waits for the IPv6
# connect to time out before trying IPv4 (10s+ on this machine, worse under
# launchd). Sorting A records first fixes the delay while keeping IPv6 as a
# fallback. Set FINANCE_PREFER_IPV4=0 to use the system order.
_PREFER_IPV4 = os.environ.get("FINANCE_PREFER_IPV4", "1").strip().lower() not in (
    "0", "false", "no")
_ORIGINAL_GETADDRINFO = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    results = _ORIGINAL_GETADDRINFO(*args, **kwargs)
    if not _PREFER_IPV4 or len(results) < 2:
        return results
    return ([row for row in results if row[0] == socket.AF_INET]
            + [row for row in results if row[0] != socket.AF_INET])


if _PREFER_IPV4:
    socket.getaddrinfo = _ipv4_first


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
