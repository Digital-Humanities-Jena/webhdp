"""Short-lived authority to stream one verified asset without browser buffering."""

import hashlib
import hmac
import time
import unicodedata

from flask import current_app
from itsdangerous import BadData, URLSafeTimedSerializer

LIFETIME = 90


def _signer():
    secret = current_app.config.get("JWT_SECRET_KEY") or current_app.config["SECRET_KEY"]
    return URLSafeTimedSerializer(
        secret, salt="webhdp-staged-manifest-download-v1", signer_kwargs={"digest_method": hashlib.sha256}
    )


def cookie_name(asset):
    return "hdm_download_" + hashlib.sha256(asset.encode()).hexdigest()[:20]


def issue(jwt, session_id, record_id, asset, raw_descriptor, transport, origin):
    claims = {key: jwt.get(key) for key in ("sub", "jti", "exp", "token_version")}
    return _signer().dumps(
        [
            claims,
            session_id,
            record_id,
            hashlib.sha256(asset.encode()).hexdigest(),
            hashlib.sha256(raw_descriptor).hexdigest(),
            transport,
            origin,
        ]
    )


def redeem(value, session_id, record_id, asset, transport, origin):
    try:
        claims, sid, rid, key, edition, mode, issuer = _signer().loads(value, max_age=LIFETIME)
        valid = (
            sid == session_id
            and rid == record_id
            and mode == transport
            and issuer == origin
            and hmac.compare_digest(key, hashlib.sha256(asset.encode()).hexdigest())
            and (claims["exp"] is None or int(claims["exp"]) > time.time())
        )
    except (ValueError, KeyError, TypeError, BadData):
        return None
    if not valid:
        return None
    from services.user_auth_state import token_revoked

    return (int(claims["sub"]), edition) if not token_revoked(claims) else None


def attachment_name(name):
    """Retain Unicode names while removing control, bidirectional and path characters."""
    value = "".join("_" if c in "/\\" or unicodedata.category(c) in {"Cc", "Cf", "Cs"} else c for c in name)
    return value.strip(" .") or "download"
