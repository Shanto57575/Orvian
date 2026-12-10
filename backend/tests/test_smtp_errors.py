"""SMTP credential failures are reported plainly and are not retried."""

import smtplib
import uuid
from unittest.mock import MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.email import EmailConfigurationError, _smtp_login, deliver_outbox_message
from app.db.models import EmailOutbox

GMAIL_535 = (
    b"5.7.8 Username and Password not accepted. For more information, go to\n"
    b"5.7.8  https://support.google.com/mail/?p=BadCredentials"
)


def _server(auth_methods: str) -> MagicMock:
    server = MagicMock(spec=smtplib.SMTP)
    server.esmtp_features = {"auth": auth_methods}
    return server


def test_rejected_login_surfaces_the_real_535_reply() -> None:
    """smtplib.login() would retry with LOGIN after Gmail hangs up, hiding the 535."""
    server = _server(" LOGIN PLAIN XOAUTH2")
    server.auth.side_effect = smtplib.SMTPAuthenticationError(535, GMAIL_535)

    with pytest.raises(EmailConfigurationError) as info:
        _smtp_login(server, "me@gmail.com", "wrong password")

    message = str(info.value)
    assert "535" in message
    assert "Username and Password not accepted" in message
    assert "App Password" in message
    assert "wrong password" not in message
    server.auth.assert_called_once()
    assert server.auth.call_args.args[0] == "PLAIN"
    server.login.assert_not_called()


def test_login_falls_back_when_plain_is_not_offered() -> None:
    server = _server(" LOGIN")
    _smtp_login(server, "me@example.com", "secret")
    server.login.assert_called_once_with("me@example.com", "secret")
    server.auth.assert_not_called()


@pytest.mark.asyncio
async def test_outbox_does_not_retry_configuration_errors(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    outbox_id = uuid.uuid4()
    msg = EmailOutbox(
        id=outbox_id,
        recipient="otp@example.com",
        subject="Code",
        body_text="123456",
        body_html=None,
        status="pending",
        attempts=0,
        max_retries=3,
    )
    db_session.add(msg)
    await db_session.commit()

    calls = 0

    async def bad_credentials(*args: object, **kwargs: object) -> None:
        nonlocal calls
        calls += 1
        raise EmailConfigurationError("SMTP login rejected (535): check SMTP_PASSWORD")

    monkeypatch.setattr("app.auth.email.send_email", bad_credentials)

    assert await deliver_outbox_message(outbox_id) is False
    await db_session.refresh(msg)
    assert calls == 1
    assert msg.status == "failed"
    assert msg.attempts == 1
    assert "535" in str(msg.last_error)


def _smtp_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USER", "sender@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "app-password")


@pytest.mark.asyncio
async def test_hang_up_error_after_acceptance_does_not_resend(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: Gmail dropping the connection at QUIT made the outbox send a second copy."""
    _smtp_settings(monkeypatch)
    server = _server(" PLAIN")
    server.quit.side_effect = smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
    monkeypatch.setattr("smtplib.SMTP", MagicMock(return_value=server))

    outbox_id = uuid.uuid4()
    db_session.add(
        EmailOutbox(
            id=outbox_id,
            recipient="person@example.com",
            subject="Verify your Orvian account",
            body_text="code",
            status="pending",
            attempts=0,
            max_retries=3,
        )
    )
    await db_session.commit()

    assert await deliver_outbox_message(outbox_id) is True
    server.send_message.assert_called_once()
    server.close.assert_called_once()
    db_session.expire_all()
    row = await db_session.get(EmailOutbox, outbox_id)
    assert row is not None and row.status == "sent" and row.attempts == 0


def test_failed_send_closes_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.auth.email import _send_smtp_sync

    _smtp_settings(monkeypatch)
    server = _server(" PLAIN")
    server.send_message.side_effect = smtplib.SMTPRecipientsRefused({})
    monkeypatch.setattr("smtplib.SMTP", MagicMock(return_value=server))

    with pytest.raises(smtplib.SMTPRecipientsRefused):
        _send_smtp_sync("person@example.com", "Subject", "Body", None)
    server.close.assert_called_once()
    server.quit.assert_not_called()
