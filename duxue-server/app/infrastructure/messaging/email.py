"""Send a single transactional email with the server's SMTP account."""

from __future__ import annotations

import smtplib
import ssl
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import parseaddr

from app.bootstrap.settings import settings
from app.infrastructure.i18n.locale_context import (
    current_locale_context,
    default_locale_for_region,
)


class MailConfigurationError(RuntimeError):
    pass


def render_email_code(code: str, *, locale: str | None = None) -> tuple[str, str]:
    """Return ``(subject, body)`` localized by explicit locale, request context, or region default."""
    resolved = locale
    if not resolved:
        ctx = current_locale_context()
        resolved = ctx.ui_locale if ctx is not None else default_locale_for_region()
    if (resolved or "").lower().startswith("zh"):
        return (
            "知芽登录验证码",
            f"您的知芽验证码是 {code}，10 分钟内有效。若非本人操作，请忽略此邮件。",
        )
    return (
        "Zhiya Verification Code",
        (
            f"Your Zhiya verification code is {code}. It expires in 10 minutes. "
            "If you did not request this code, please ignore this email."
        ),
    )


def send_email_code(*, recipient: str, code: str, locale: str | None = None) -> None:
    if not all((settings.mail_host, settings.mail_port, settings.mail_user, settings.mail_password, settings.mail_from)):
        raise MailConfigurationError("SMTP is not configured")
    subject, body = render_email_code(code, locale=locale)
    message = EmailMessage()
    message["From"] = Address(display_name="zhiya", addr_spec=parseaddr(settings.mail_from)[1])
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    if settings.mail_secure:
        with smtplib.SMTP_SSL(settings.mail_host, settings.mail_port, timeout=10, context=context) as smtp:
            smtp.login(settings.mail_user, settings.mail_password)
            smtp.send_message(message)
    else:
        with smtplib.SMTP(settings.mail_host, settings.mail_port, timeout=10) as smtp:
            smtp.starttls(context=context)
            smtp.login(settings.mail_user, settings.mail_password)
            smtp.send_message(message)
