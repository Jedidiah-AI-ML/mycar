"""Make a VAPID key pair for web push (Phase 6, ADR-017).

    cd backend
    uv run python -m app.services.notify.vapid

VAPID ("Voluntary Application Server Identification") is how a push service knows a message
really comes from AutoCare: the server signs each push with the private key, and browsers
were given the public key when they subscribed. Put both in .env (and on Railway). Keep the
private key secret; changing the pair means every browser has to subscribe again.
"""

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def new_pair() -> tuple[str, str]:
    """(public, private), both base64url: the forms pywebpush and browsers expect."""
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, "big")
    enc, fmt = serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    public = key.public_key().public_bytes(enc, fmt)
    return b64url(public), b64url(private)


if __name__ == "__main__":
    pub, priv = new_pair()
    print("Add these to .env (keep the private key secret):")
    print(f"VAPID_PUBLIC_KEY={pub}")
    print(f"VAPID_PRIVATE_KEY={priv}")
