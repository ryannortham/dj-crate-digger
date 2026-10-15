"""OpenAI Decisions API client."""

from __future__ import annotations

import time

import httpx

from crate_digger.app.config import DecisionsConfig
from crate_digger.judging.questions import Question


class DecisionsError(RuntimeError):
    pass


RETRY_STATUSES = {429, 500, 502, 503, 504}


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    try:
        return min(float(response.headers.get("retry-after", "")), 60.0)
    except ValueError:
        return min(2.0**attempt, 30.0)


class DecisionsClient:
    def __init__(self, config: DecisionsConfig, transport: httpx.BaseTransport | None = None):
        self.config = config
        self.transport = transport

    def ask(self, text: str, questions: list[Question]) -> tuple[dict[str, float | None], int]:
        """Return values by question name and the input tokens billed."""
        key = self.config.api_key.read()
        if not key:
            raise DecisionsError(f"No Decisions API key: set {self.config.api_key.sources()}")
        payload = {
            "model": self.config.model,
            "input": text,
            "questions": [question.payload() for question in questions],
        }
        try:
            with httpx.Client(
                base_url=self.config.base_url,
                timeout=self.config.timeout_seconds,
                transport=self.transport,
            ) as client:
                for attempt in range(self.config.max_retries + 1):
                    response = client.post(
                        "/decisions", headers={"Authorization": f"Bearer {key}"}, json=payload
                    )
                    if (
                        response.status_code not in RETRY_STATUSES
                        or attempt == self.config.max_retries
                    ):
                        break
                    time.sleep(_retry_delay(response, attempt))
                response.raise_for_status()
                body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise DecisionsError(f"Decisions request failed: {error}") from error
        by_name = {question.name: question for question in questions}
        values: dict[str, float | None] = {question.name: None for question in questions}
        for answer in body.get("answers", []):
            question = by_name.get(str(answer.get("name")))
            if question:
                try:
                    values[question.name] = question.value(answer)
                except (KeyError, TypeError, ValueError):
                    values[question.name] = None
        usage = body.get("usage") or {}
        tokens = int(usage.get("input_tokens") or usage.get("total_tokens") or len(text) // 4)
        return values, tokens
