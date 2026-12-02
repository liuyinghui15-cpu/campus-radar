"""Read-only mail access helpers."""

from .reader import ImapReader, MailMessage, MailReadError, parse_message

__all__ = ["ImapReader", "MailMessage", "MailReadError", "parse_message"]
