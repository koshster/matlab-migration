"""Google OAuth ID-token verification and pending-registration tokens.

Students authenticate via Google Identity Services (`@ucsd.edu`). This module
verifies the signed Google OIDC ID token server-side, enforces institutional
domain rules, and mints short-lived pending tokens when a student is not yet on
any imported roster and must supply their PID once.
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi import HTTPException, status
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from jwt import PyJWTError

from app.core.config import settings

_GOOGLE_ISSUERS = frozenset({"accounts.google.com", "https://accounts.google.com"})
_PENDING_TOKEN_TYPE = "google_pending"
_PENDING_TTL_MINUTES = 10


@dataclass(frozen=True)
class GoogleIdentity:
    """Verified Google identity claims extracted from an OIDC ID token."""

    sub: str
    email: str
    first_name: str
    last_name: str


def _verify_sync(credential: str, client_id: str) -> dict[str, Any]:
    # google-auth verify_oauth2_token returns untyped Any under strict mypy.
    claims: dict[str, Any] = id_token.verify_oauth2_token(  # type: ignore[no-untyped-call]
        credential,
        google_requests.Request(),
        client_id,
    )
    return claims


async def verify_google_id_token(credential: str) -> GoogleIdentity:
    """Verify a Google Identity Services ID token and enforce UCSD domain policy."""
    client_id = settings.google_client_id
    if not client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not configured on this server",
        )

    try:
        claims = await asyncio.to_thread(_verify_sync, credential, client_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Google sign-in token",
        ) from exc

    if claims.get("iss") not in _GOOGLE_ISSUERS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google token issuer",
        )

    if claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google account email is not verified",
        )

    sub = str(claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip().lower()
    if not sub or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google token is missing required identity claims",
        )

    allowed_domain = settings.google_allowed_domain.strip().lower()
    if allowed_domain:
        hosted_domain = str(claims.get("hd") or "").strip().lower()
        if hosted_domain != allowed_domain or not email.endswith(f"@{allowed_domain}"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Only @{allowed_domain} Google accounts are permitted",
            )

    given_name = str(claims.get("given_name") or "").strip()
    family_name = str(claims.get("family_name") or "").strip()
    if not given_name:
        given_name = email.split("@", 1)[0]

    return GoogleIdentity(
        sub=sub,
        email=email,
        first_name=given_name[:128],
        last_name=family_name[:128],
    )


def create_google_pending_token(identity: GoogleIdentity) -> str:
    """Mint a short-lived signed token carrying verified Google claims until PID entry."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "typ": _PENDING_TOKEN_TYPE,
        "sub": identity.sub,
        "email": identity.email,
        "first_name": identity.first_name,
        "last_name": identity.last_name,
        "exp": now + timedelta(minutes=_PENDING_TTL_MINUTES),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_google_pending_token(token: str) -> GoogleIdentity:
    """Decode and validate a pending Google registration token."""
    try:
        payload: dict[str, Any] = jwt.decode(
            token, settings.secret_key, algorithms=[settings.jwt_algorithm]
        )
    except PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google sign-in session expired; please sign in with Google again",
        ) from exc

    if payload.get("typ") != _PENDING_TOKEN_TYPE:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid pending registration token",
        )

    sub = str(payload.get("sub") or "").strip()
    email = str(payload.get("email") or "").strip().lower()
    if not sub or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid pending registration token claims",
        )

    return GoogleIdentity(
        sub=sub,
        email=email,
        first_name=str(payload.get("first_name") or "").strip()[:128],
        last_name=str(payload.get("last_name") or "").strip()[:128],
    )
