"""Redact diagnostic storage; interactive login instructions stay transient."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from crate_digger.plugins import SecretRef

REDACTED = "[redacted]"
SENSITIVE = r"(?:authorization|password|passwd|api[_-]?key|(?:access[_-]?|refresh[_-]?|session[_-]?)?token|(?:client[_-]?)?secret|credentials?|(?:set[-_]?)?cookies?|signature|(?:device|user)[_-]?code)"
KEY = re.compile(rf"^(?:{SENSITIVE}|headers|response_body|private_key)$", re.I)
ASSIGNMENT = re.compile(
    rf"""(["']?\b{SENSITIVE}["']?\s*[:=]\s*)(?:\[redacted\]|"[^"]*"|'[^']*'|[^\s,;&}}\]]+)""", re.I
)


class Redactor:
    def __init__(self, config: Any = None, extra: tuple[str, ...] = ()):
        self.secrets = set(filter(None, extra))

        def visit(value):
            if isinstance(value, SecretRef):
                try:
                    secret = value.read()
                except (OSError, UnicodeError):
                    # An unreadable credential must not prevent stored-data diagnosis.
                    secret = ""
                if secret:
                    self.secrets.add(secret)
            elif isinstance(value, BaseModel):
                for key in type(value).model_fields:
                    visit(getattr(value, key))
            elif isinstance(value, dict):
                for item in value.values():
                    visit(item)

        visit(config)

    def text(self, value: str, limit: int = 8192) -> str:
        for secret in sorted(self.secrets, key=len, reverse=True):
            value = value.replace(secret, REDACTED)
        value = re.sub(
            r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
            REDACTED,
            value,
            flags=re.S,
        )
        value = re.sub(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+", rf"\1 {REDACTED}", value)
        value = re.sub(r"(https?://)[^/\s@]+@", rf"\1{REDACTED}@", value)
        value = ASSIGNMENT.sub(lambda m: m[1] + REDACTED, value)
        return value[:limit]

    def clean(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {
                self.text(str(key)): REDACTED if KEY.fullmatch(str(key)) else self.clean(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self.clean(item) for item in value]
        if isinstance(value, str):
            return self.text(value)
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return "[omitted]"
