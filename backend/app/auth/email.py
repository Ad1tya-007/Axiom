"""Transactional password reset email delivery (Resend HTTP API, SMTP, and strict dev fallback)."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import smtplib
import ssl
import sys
from email.message import EmailMessage
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings, get_settings

RESEND_EMAILS_URL = "https://api.resend.com/emails"
_HTTP_TIMEOUT_SECONDS = 10.0
_LOGGER_NAME = "axiom.auth.email"
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})


class EmailDeliveryError(Exception):
    """Raised when an upstream email provider fails. Never embeds tokens or API keys."""


def _emit_email_event(event: str, *, channel: str, status: str) -> None:
    logger = logging.getLogger(_LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    logger.info(
        json.dumps(
            {"event": event, "channel": channel, "status": status},
            sort_keys=True,
        )
    )


def is_local_dev_fallback_allowed(settings: Settings) -> bool:
    """Permit stderr dev output only for local HTTP development environments."""

    if settings.axiom_env.lower() != "development":
        return False
    parsed = urlsplit(settings.app_public_url)
    return parsed.scheme == "http" and (parsed.hostname or "").lower() in _LOCAL_HOSTS


def build_email_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_HTTP_TIMEOUT_SECONDS)


def _render_reset_bodies(reset_url: str) -> tuple[str, str]:
    text_body = (
        "You requested a password reset for your Axiom account.\n\n"
        f"Reset your password using this link (expires in 30 minutes):\n{reset_url}\n\n"
        "If you did not request a password reset, you can safely ignore this email."
    )
    escaped_url = html.escape(reset_url, quote=True)
    html_body = (
        "<p>You requested a password reset for your Axiom account.</p>"
        f'<p><a href="{escaped_url}">Reset your password</a> (this link expires in 30 minutes).</p>'
        "<p>If you did not request a password reset, you can safely ignore this email.</p>"
    )
    return text_body, html_body


async def _send_via_resend(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str,
    settings: Settings,
) -> None:
    api_key = settings.resend_api_key.get_secret_value()
    try:
        async with build_email_http_client() as client:
            response = await client.post(
                RESEND_EMAILS_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": settings.email_from,
                    "to": [to_email],
                    "subject": subject,
                    "text": text_body,
                    "html": html_body,
                },
            )
    except httpx.HTTPError as exc:
        raise EmailDeliveryError("Resend delivery request failed.") from exc

    if not (200 <= response.status_code < 300):
        raise EmailDeliveryError(
            f"Resend delivery rejected with status {response.status_code}."
        )


def _send_via_smtp_sync(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str,
    settings: Settings,
) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.email_from
    message["To"] = to_email
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")

    try:
        with smtplib.SMTP(
            settings.smtp_host,
            settings.smtp_port,
            timeout=_HTTP_TIMEOUT_SECONDS,
        ) as server:
            server.ehlo()
            if settings.smtp_use_tls:
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            if settings.smtp_username:
                server.login(
                    settings.smtp_username,
                    settings.smtp_password.get_secret_value(),
                )
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailDeliveryError("SMTP delivery failed.") from exc


async def send_password_reset_email(
    *,
    to_email: str,
    reset_url: str,
    settings: Settings | None = None,
) -> str:
    """Deliver a password reset link using Resend, SMTP, or local-dev stderr fallback."""

    resolved = settings if settings is not None else get_settings()
    subject = "Reset your Axiom password"
    text_body, html_body = _render_reset_bodies(reset_url)

    if resolved.resend_api_key.get_secret_value() and resolved.email_from:
        await _send_via_resend(
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            settings=resolved,
        )
        _emit_email_event("auth.password_reset_email", channel="resend", status="sent")
        return "resend"

    if resolved.smtp_host and resolved.email_from:
        await asyncio.to_thread(
            _send_via_smtp_sync,
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            settings=resolved,
        )
        _emit_email_event("auth.password_reset_email", channel="smtp", status="sent")
        return "smtp"

    if is_local_dev_fallback_allowed(resolved):
        sys.stderr.write(
            f"[DEV ONLY] Password reset link for {to_email}: {reset_url}\n"
        )
        sys.stderr.flush()
        return "dev_stderr"

    _emit_email_event("auth.password_reset_email", channel="none", status="unconfigured")
    return "unconfigured"
