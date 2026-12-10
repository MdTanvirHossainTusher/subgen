"""Outgoing email over SMTP. Without SMTP_HOST the message is logged instead (development)."""
from __future__ import annotations

import asyncio
import html
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid

from .settings import get_settings

logger = logging.getLogger("subgen.mail")


def _send_sync(to: str, subject: str, text: str, html_body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"] = s.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=s.mail_from.split("@")[-1].strip("> ") or None)
    msg.set_content(text)
    msg.add_alternative(html_body, subtype="html")
    context = ssl.create_default_context()
    if s.smtp_ssl:
        server: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30, context=context)
    else:
        server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30)
    with server:
        if s.smtp_starttls and not s.smtp_ssl:
            server.starttls(context=context)
        if s.smtp_username:
            server.login(s.smtp_username, s.smtp_password)
        server.send_message(msg)


async def send_mail(to: str, subject: str, text: str, button: tuple[str, str] | None = None) -> None:
    s = get_settings()
    paragraphs = "".join(f"<p>{html.escape(p)}</p>" for p in text.split("\n\n"))
    cta = ""
    if button:
        label, url = button
        cta = (f'<p><a href="{html.escape(url)}" style="display:inline-block;padding:12px 20px;'
               f'background:#f5c518;color:#111;text-decoration:none;border-radius:6px;font-weight:600">'
               f"{html.escape(label)}</a></p>")
        text = f"{text}\n\n{label}: {url}"
    html_body = (f'<div style="font-family:system-ui,sans-serif;max-width:520px;margin:auto;color:#222">'
                 f"<h2>SubGen</h2>{paragraphs}{cta}"
                 f'<p style="color:#888;font-size:12px">SubGen · a product of {html.escape(s.company_name)}</p></div>')
    if not s.smtp_host:
        logger.warning("SMTP not configured; email to %s not sent.\nSubject: %s\n%s", to, subject, text)
        return
    await asyncio.to_thread(_send_sync, to, subject, text, html_body)
