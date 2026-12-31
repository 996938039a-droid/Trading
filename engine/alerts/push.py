"""Notifications to the owner's phone from the web app itself (Web Push).

The signing key is made on this computer and kept in data/. Phones register from the app.
"""

import base64
import json
from pathlib import Path

from engine import env
from engine.publish import cloud

DATA = Path(__file__).resolve().parents[2] / "data"
APP = "https://trading-dashboard-chi-pink.vercel.app"


def key_file(folder: Path | None = None) -> Path:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    path = (folder or DATA) / "push_key.pem"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return path


def public_key(folder: Path | None = None) -> str:
    from cryptography.hazmat.primitives import serialization

    key = serialization.load_pem_private_key(key_file(folder).read_bytes(), password=None)
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def deliver(subscription: dict, payload: str, folder: Path | None = None) -> int:
    """Send to one phone. Returns the push service's status code."""
    from pywebpush import WebPushException, webpush

    try:
        webpush(subscription, payload, vapid_private_key=str(key_file(folder)),
                vapid_claims={"sub": env.get("ALERT_CONTACT") or "mailto:alerts@example.com"}, ttl=12 * 3600, timeout=20)
    except WebPushException as error:
        return getattr(error.response, "status_code", 0) or 0
    except OSError:
        return 0
    return 201


def send(text: str, path: str = "", say=print, request=cloud.call, post=deliver) -> bool:
    """To every registered phone. True if at least one took it."""
    if not cloud.settings():
        return False
    try:
        phones = request("GET", "push_subscriptions?select=endpoint,p256dh,auth") or []
        sent = 0
        for phone in phones:
            status = post({"endpoint": phone["endpoint"], "keys": {"p256dh": phone["p256dh"], "auth": phone["auth"]}},
                          json.dumps({"title": "Trading (fake money)", "body": text[:1500], "url": f"{APP}/#{path}"}))
            if status in (404, 410):  # that phone no longer wants them
                request("DELETE", "push_subscriptions?endpoint=eq." + cloud.quote(phone["endpoint"]))
            sent += 200 <= status < 300
    except (cloud.CloudError, KeyError, ValueError) as error:
        say(f"  phone notification failed: {error}")
        return False
    return bool(sent)
