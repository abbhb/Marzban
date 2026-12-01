"""Multiple owner-managed subscription links, using the existing MGMA policy."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import update
from sqlalchemy.orm import Session, selectinload
from starlette.requests import Request

from app.db.models import SubscriptionAccessClient, SubscriptionAccessLink, User
from app.models.subscription_links import SubscriptionLinkResponse
from app.services.mgma import (
    MGMA_TOKEN_BYTES,
    MgmaConfigurationError,
    MgmaTokenRejected,
    _eligible_user,
    _utc_naive,
    build_public_subscription_url,
    digest_token,
    ensure_token_issuable,
    get_real_client_ip,
    get_settings,
    require_token_pepper,
)

MAX_CLIENTS_PER_LINK = 20


def _cipher() -> Fernet:
    key = hmac.new(
        require_token_pepper().encode("utf-8"),
        b"marzban:portal-subscription-links:v1",
        hashlib.sha256,
    ).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def create_link(
    db: Session, user: User, name: str = "", *, now: datetime | None = None,
) -> SubscriptionAccessLink:
    ensure_token_issuable(db, user, now=now)
    issued_at = _utc_naive(now)
    ttl = get_settings(db).ttl_seconds
    token = secrets.token_urlsafe(MGMA_TOKEN_BYTES)
    link = SubscriptionAccessLink(
        user_id=user.id,
        name=name,
        subscription_token=user.subscription_token,
        token_digest=digest_token(token),
        encrypted_token=_cipher().encrypt(token.encode("ascii")).decode("ascii"),
        issued_at=issued_at,
        expires_at=issued_at + timedelta(seconds=ttl) if ttl else None,
        ttl_seconds=ttl,
    )
    db.add(link)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(link)
    return link


def link_status(link: SubscriptionAccessLink, *, now: datetime | None = None) -> str:
    if link.expires_at is not None and link.expires_at <= _utc_naive(now):
        return "expired"
    if link.consumed_at is not None:
        return "consumed"
    return "active"


def link_response(link: SubscriptionAccessLink, user: User) -> SubscriptionLinkResponse:
    status = link_status(link)
    if link.subscription_token != user.subscription_token:
        status = "unavailable"
    return SubscriptionLinkResponse(
        id=link.id,
        name=link.name,
        issued_at=link.issued_at,
        expires_at=link.expires_at,
        ttl_seconds=link.ttl_seconds,
        status=status,
        can_reveal=status == "active",
        clients=sorted(link.clients, key=lambda client: client.last_seen_at, reverse=True),
    )


def list_links(db: Session, user: User) -> list[SubscriptionLinkResponse]:
    links = db.query(SubscriptionAccessLink).options(selectinload(SubscriptionAccessLink.clients)).filter(
        SubscriptionAccessLink.user_id == user.id,
    ).order_by(SubscriptionAccessLink.issued_at.desc(), SubscriptionAccessLink.id.desc()).all()
    result = [link_response(link, user) for link in links]
    # Existing one-time grants have no recoverable plaintext. Keep them visible
    # and independently revocable instead of silently orphaning a working URL.
    if user.sub_access_token_digest and user.sub_access_issued_at:
        status = "active"
        if user.sub_access_expires_at and user.sub_access_expires_at <= _utc_naive():
            status = "expired"
        elif user.sub_access_consumed_at:
            status = "consumed"
        issued = user.sub_access_issued_at
        expires = user.sub_access_expires_at
        result.append(SubscriptionLinkResponse(
            id=0,
            name="",
            issued_at=issued,
            expires_at=expires,
            ttl_seconds=int((expires - issued).total_seconds()) if expires else 0,
            status=status,
            can_reveal=False,
        ))
    return result


def get_link(db: Session, user: User, link_id: int) -> SubscriptionAccessLink | None:
    return db.query(SubscriptionAccessLink).filter(
        SubscriptionAccessLink.id == link_id,
        SubscriptionAccessLink.user_id == user.id,
    ).first()


def reveal_link(link: SubscriptionAccessLink, user: User, base_url: str) -> str:
    if link_status(link) != "active" or link.subscription_token != user.subscription_token:
        raise MgmaTokenRejected()
    try:
        token = _cipher().decrypt(link.encrypted_token.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError, UnicodeError):
        raise MgmaConfigurationError("Subscription link cannot be decrypted") from None
    if not hmac.compare_digest(digest_token(token), link.token_digest):
        raise MgmaConfigurationError("Subscription link cannot be decrypted")
    return build_public_subscription_url(user.subscription_token, token, base_url=base_url)


def delete_all_links(db: Session, user: User) -> None:
    # Use ORM cascades as well as database FKs: the existing SQLite connection
    # does not require PRAGMA foreign_keys, and must still remove client rows.
    for link in db.query(SubscriptionAccessLink).filter(SubscriptionAccessLink.user_id == user.id):
        db.delete(link)


def validate_link_token(db: Session, digest: str, current_time: datetime, settings, *, consume=None, expected_user_id=None) -> User:
    link = db.query(SubscriptionAccessLink).filter(SubscriptionAccessLink.token_digest == digest).first()
    if link is None:
        raise MgmaTokenRejected()
    user = link.user
    if (
        user is None
        or (expected_user_id is not None and user.id != expected_user_id)
        or link.subscription_token != user.subscription_token
        or not hmac.compare_digest(link.token_digest, digest)
        or link_status(link, now=current_time) != "active"
        or not _eligible_user(user, current_time)
    ):
        raise MgmaTokenRejected()
    should_consume = settings.single_use if consume is None else consume
    if should_consume:
        result = db.execute(update(SubscriptionAccessLink).where(
            SubscriptionAccessLink.id == link.id,
            SubscriptionAccessLink.token_digest == digest,
            SubscriptionAccessLink.consumed_at.is_(None),
            SubscriptionAccessLink.expires_at.is_(None) | (SubscriptionAccessLink.expires_at > current_time),
        ).values(consumed_at=current_time))
        if result.rowcount != 1:
            db.rollback()
            raise MgmaTokenRejected()
        db.commit()
    return user


def _text(value: str | None, limit: int) -> str:
    return " ".join((value or "").split())[:limit]


def _client_name(user_agent: str) -> str:
    match = re.match(
        r"^(shadowrocket|clash-verge|clash[-.]?meta|flclash|mihomo|clash|stash|"
        r"sing-box|SFA|SFI|SFM|SFT|karing|hiddify(?:next)?|v2rayNG|v2rayN|"
        r"streisand|happ|outline|shadowsocks)(?=[/\s\d;(-]|$)",
        user_agent, re.IGNORECASE,
    )
    return match.group(1) if match else ""


def record_client(
    db: Session, request: Request, user: User, user_agent: str, client_type: str | None = None,
) -> None:
    """Record an authorized request; commit together with update_user_sub().

    Metadata is self-reported, not a device binding or live connection list.
    Source IP uses the existing trusted-proxy boundary. The parent write locks
    concurrent observations on SQLite/MySQL before their fingerprint upsert.
    """
    token = request.query_params.get("token", "")
    if not token:
        return
    digest = digest_token(token)
    locked = db.execute(update(SubscriptionAccessLink).where(
        SubscriptionAccessLink.user_id == user.id,
        SubscriptionAccessLink.subscription_token == user.subscription_token,
        SubscriptionAccessLink.token_digest == digest,
    ).values(id=SubscriptionAccessLink.id))
    if locked.rowcount != 1:
        return
    link = db.query(SubscriptionAccessLink).filter(SubscriptionAccessLink.token_digest == digest).one()
    headers = request.headers
    ua = _text(user_agent, 512)
    device_name = _text(headers.get("x-device-model") or headers.get("x-device-name"), 128)
    device_os = _text(headers.get("x-device-os"), 128)
    device_id = _text(headers.get("x-hwid"), 128)
    fingerprint = hashlib.sha256(json.dumps(
        [ua, client_type, device_name, device_os, device_id], ensure_ascii=True,
    ).encode("ascii")).hexdigest()
    now = _utc_naive()
    clients = db.query(SubscriptionAccessClient).filter(SubscriptionAccessClient.link_id == link.id)
    client = clients.filter(SubscriptionAccessClient.fingerprint == fingerprint).first()
    if client is None:
        if clients.count() >= MAX_CLIENTS_PER_LINK:
            db.delete(clients.order_by(SubscriptionAccessClient.last_seen_at, SubscriptionAccessClient.id).first())
        client = SubscriptionAccessClient(
            link_id=link.id, fingerprint=fingerprint, user_agent=ua,
            client_name=_client_name(ua), client_type=client_type,
            device_name=device_name or None, device_os=device_os or None,
            device_id=device_id or None, first_seen_at=now,
            request_count=0,
        )
        db.add(client)
    client.last_ip = get_real_client_ip(request)
    client.last_seen_at = now
    client.request_count += 1
    db.flush()
