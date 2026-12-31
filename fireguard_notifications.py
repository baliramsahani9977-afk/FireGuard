"""SMTP delivery and message construction for FireGuard notifications."""

from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
import html
import logging
import os
import smtplib
import ssl
from typing import Mapping

logger = logging.getLogger("fireguard.notifications")


@dataclass(frozen=True)
class SMTPConfig:
    host: str
    port: int
    username: str
    password: str
    from_email: str
    recipient: str
    cooldown_seconds: int
    incident_reset_seconds: int

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "SMTPConfig":
        env = os.environ if environ is None else environ
        names = ("SMTP_HOST", "SMTP_PORT", "SMTP_FROM_EMAIL", "FIRE_ALERT_EMAIL")
        missing = [name for name in names if not env.get(name, "").strip()]
        username, password = env.get("SMTP_USERNAME", "").strip(), env.get("SMTP_PASSWORD", "").strip()
        if bool(username) != bool(password):
            missing.extend(["SMTP_USERNAME", "SMTP_PASSWORD"])
        if missing:
            raise ValueError("Email notifications are not configured. Set: " + ", ".join(dict.fromkeys(missing)))
        try:
            port = int(env["SMTP_PORT"])
        except (ValueError, KeyError) as exc:
            raise ValueError("SMTP_PORT must be a valid TCP port number.") from exc
        if not 1 <= port <= 65535:
            raise ValueError("SMTP_PORT must be between 1 and 65535.")
        try:
            cooldown = int(env.get("FIRE_ALERT_COOLDOWN_SECONDS", "300"))
        except ValueError as exc:
            raise ValueError("FIRE_ALERT_COOLDOWN_SECONDS must be an integer.") from exc
        if not 0 <= cooldown <= 86400:
            raise ValueError("FIRE_ALERT_COOLDOWN_SECONDS must be between 0 and 86400.")
        try:
            incident_reset = int(env.get("FIRE_ALERT_INCIDENT_RESET_SECONDS", "120"))
        except ValueError as exc:
            raise ValueError("FIRE_ALERT_INCIDENT_RESET_SECONDS must be an integer.") from exc
        if not 0 <= incident_reset <= 86400:
            raise ValueError("FIRE_ALERT_INCIDENT_RESET_SECONDS must be between 0 and 86400.")
        for name in ("SMTP_FROM_EMAIL", "FIRE_ALERT_EMAIL"):
            address = parseaddr(env[name].strip())[1]
            if not address or "@" not in address:
                raise ValueError(f"{name} must contain a valid email address.")
        return cls(
            host=env["SMTP_HOST"].strip(), port=port, username=username, password=password,
            from_email=env["SMTP_FROM_EMAIL"].strip(), recipient=env["FIRE_ALERT_EMAIL"].strip(),
            cooldown_seconds=cooldown, incident_reset_seconds=incident_reset,
        )

    def masked_recipient(self) -> str:
        address = parseaddr(self.recipient)[1]
        local, domain = address.rsplit("@", 1)
        visible = local[:1] if local else "*"
        return f"{visible}{'*' * min(max(len(local) - 1, 2), 8)}@{domain}"


def notification_config_status() -> dict[str, object]:
    try:
        config = SMTPConfig.from_env()
        return {"configured": True, "recipient": config.masked_recipient(), "cooldown_seconds": config.cooldown_seconds,
                "incident_reset_seconds": config.incident_reset_seconds, "message": "SMTP notification service is configured."}
    except ValueError as exc:
        return {"configured": False, "recipient": None, "cooldown_seconds": None,
                "incident_reset_seconds": None, "message": str(exc)}


def build_email(*, subject: str, title: str, source: str, confidence: float | None,
                detected_at: str, test: bool = False) -> EmailMessage:
    safe_source = html.escape(source, quote=True)
    score_text = "Test message" if test else f"{max(0, min(1, confidence or 0)):.0%}"
    status_text = "TEST EMAIL" if test else "FIRE DETECTED"
    plain = (
        f"FireGuard AI — {status_text}\n\n"
        f"Detection status: {status_text}\n"
        f"Confidence: {score_text}\n"
        f"Detection date and time: {detected_at}\n"
        f"Detection source: {source}\n\n"
        "Follow your established emergency procedures. This automated alert may be a false positive and is not a certified fire alarm."
    )
    body = f"""<!doctype html><html><body style="margin:0;background:#f1f4f6;font-family:Arial,sans-serif;color:#17212b">
<main style="max-width:600px;margin:24px auto;background:#fff;border:1px solid #d9e0e5;border-radius:12px;overflow:hidden">
<header style="padding:22px 26px;background:#7f211c;color:#fff"><div style="font-size:12px;letter-spacing:2px">FIREGUARD AI</div><h1 style="margin:10px 0 0;font-size:24px">{html.escape(title)}</h1></header>
<section style="padding:24px 26px"><p><b>Detection status:</b> {status_text}</p><p><b>Confidence:</b> {score_text}</p><p><b>Detection date and time:</b> {html.escape(detected_at)}</p><p><b>Detection source:</b> {safe_source}</p>
<p style="margin-top:22px;padding:15px;background:#fff4e6;border-left:4px solid #e48b24"><b>Follow your established emergency procedures.</b> This automated alert may be a false positive and is not a certified fire alarm.</p>
</section><footer style="padding:15px 26px;background:#f6f8f9;color:#52606b;font-size:12px">FireGuard AI hazard monitoring</footer></main></body></html>"""
    message = EmailMessage()
    message["Subject"] = subject
    message.set_content(plain)
    message.add_alternative(body, subtype="html")
    return message


def _send(config: SMTPConfig, message: EmailMessage) -> None:
    sender = parseaddr(config.from_email)[1]
    recipient = parseaddr(config.recipient)[1]
    message["From"] = config.from_email if "<" in config.from_email else formataddr(("FireGuard AI", sender))
    message["To"] = recipient
    context = ssl.create_default_context()
    if config.port == 465:
        with smtplib.SMTP_SSL(config.host, config.port, timeout=15, context=context) as server:
            if config.username:
                server.login(config.username, config.password)
            server.send_message(message, from_addr=sender, to_addrs=[recipient])
        return
    with smtplib.SMTP(config.host, config.port, timeout=15) as server:
        server.ehlo()
        server.starttls(context=context)
        server.ehlo()
        if config.username:
            server.login(config.username, config.password)
        server.send_message(message, from_addr=sender, to_addrs=[recipient])


def send_email(config: SMTPConfig, message: EmailMessage) -> None:
    try:
        _send(config, message)
    except smtplib.SMTPAuthenticationError as exc:
        logger.warning("SMTP authentication failed (%s)", type(exc).__name__)
        raise RuntimeError("SMTP authentication failed. Check SMTP_USERNAME and SMTP_PASSWORD.") from exc
    except (smtplib.SMTPException, OSError, TimeoutError) as exc:
        logger.warning("SMTP delivery failed (%s)", type(exc).__name__)
        raise RuntimeError("SMTP delivery failed. Check the host, port, sender, and provider status.") from exc
