"""Record emails the outbox sends, so tests can read the codes and links in them."""

import re

import pytest

_OTP = re.compile(r"verification code is: (\d{6})")
_VERIFY_TOKEN = re.compile(r"verify-email\?token=(\S+)")


def capture_emails(
    monkeypatch: pytest.MonkeyPatch,
    *,
    otps: list[str] | None = None,
    tokens: list[dict[str, str | None]] | None = None,
) -> list[dict[str, str]]:
    """Replace real delivery with a recorder; return every email sent (to, subject, text).

    ``otps`` receives each verification code; ``tokens`` each verification email's link token
    and code. Delivery finishes before the HTTP call returns (``FinishRequestWork``).
    """
    sent: list[dict[str, str]] = []

    async def record(
        to_email: str, subject: str, text_content: str, html_content: str | None = None
    ) -> None:
        sent.append({"to": to_email, "subject": subject, "text": text_content})
        otp = _OTP.search(text_content)
        token = _VERIFY_TOKEN.search(text_content)
        if otps is not None and otp:
            otps.append(otp.group(1))
        if tokens is not None and token:
            tokens.append({"token": token.group(1), "otp": otp.group(1) if otp else None})

    monkeypatch.setattr("app.auth.email.send_email", record)
    return sent
