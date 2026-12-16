"""VAPID key generation helpers for local Web Push setup."""

from __future__ import annotations

import base64

from app.web_push import generate_vapid_keys, main


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def test_generate_vapid_keys_are_valid_p256_values():
    public, private = generate_vapid_keys()
    public_bytes = _decode(public)
    private_bytes = _decode(private)
    assert len(public_bytes) == 65 and public_bytes[0] == 4
    assert len(private_bytes) == 32 and any(private_bytes)

    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid02

    vapid = Vapid02.from_string(private)
    derived_public = vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    assert derived_public == public_bytes


def test_vapid_cli_prints_local_env_lines(capsys):
    assert main(["generate", "--subject", "mailto:user@example.invalid"]) == 0
    captured = capsys.readouterr()
    lines = dict(line.split("=", 1) for line in captured.out.strip().splitlines())
    assert set(lines) == {
        "CAMPUS_RADAR_VAPID_PUBLIC_KEY",
        "CAMPUS_RADAR_VAPID_PRIVATE_KEY",
        "CAMPUS_RADAR_VAPID_SUBJECT",
    }
    assert len(_decode(lines["CAMPUS_RADAR_VAPID_PUBLIC_KEY"])) == 65
    assert len(_decode(lines["CAMPUS_RADAR_VAPID_PRIVATE_KEY"])) == 32
    assert lines["CAMPUS_RADAR_VAPID_SUBJECT"] == "mailto:user@example.invalid"
    assert "do not commit" in captured.err


def test_vapid_cli_rejects_invalid_subject(capsys):
    assert main(["generate", "--subject", "user@example.invalid"]) == 2
    captured = capsys.readouterr()
    assert "mailto:" in captured.err
    assert captured.out == ""
