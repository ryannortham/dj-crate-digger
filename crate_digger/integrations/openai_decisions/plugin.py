"""The OpenAI Decisions API as the judge backend."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
from pydantic import Field

from crate_digger.judging.backend import JudgeBackend, JudgeError, JudgeUnavailable
from crate_digger.judging.questions import Question
from crate_digger.plugins import ConfigModel, SecretRef, secret


class OpenAIDecisionsConfig(ConfigModel):
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-6-luna"
    # Not OPENAI_API_KEY: shells often point that at a gateway key OpenAI rejects, and an
    # environment variable wins over the key file.
    api_key: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_OPENAI_API_KEY", "openai_api_key")
    )
    timeout_seconds: float = 60.0
    max_concurrency: int = Field(default=16, ge=1, le=64)
    max_retries: int = Field(default=4, ge=0, le=10)
    usd_per_million_input_tokens: float = 0.10


def question_payload(question: Question) -> dict[str, Any]:
    body: dict[str, Any] = {
        "type": question.type,
        "name": question.name,
        "instructions": question.instructions,
    }
    if question.type == "score":
        body["levels"] = [{"label": label, "description": text} for label, text in question.levels]
    return body


def value(question: Question, answer: dict[str, Any]) -> float | None:
    """Return a 0-1 value, or None for a refusal or unexpected answer."""
    if answer.get("type") == "predicate" and question.type == "predicate":
        return float(answer["probability"])
    if answer.get("type") == "score" and question.type == "score":
        return float(answer["score"]) / (len(question.levels) - 1)
    return None


RETRY_STATUSES = {429, 500, 502, 503, 504}


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    try:
        return min(float(response.headers.get("retry-after", "")), 60.0)
    except ValueError:
        return min(2.0**attempt, 30.0)


class OpenAIDecisions(JudgeBackend):
    name = "openai_decisions"
    label = "OpenAI Decisions"
    capabilities = ("predicate", "score")
    config_model = OpenAIDecisionsConfig
    moved_keys = {"decisions": "judge.openai_decisions"}
    config: OpenAIDecisionsConfig

    def __init__(self, config: OpenAIDecisionsConfig, transport: httpx.BaseTransport | None = None):
        super().__init__(config)
        self.transport = transport
        self.max_concurrency = config.max_concurrency

    @property
    def model(self) -> str:
        return self.config.model

    def available(self) -> bool:
        return bool(self.config.api_key.read())

    def health(self) -> list[str]:
        if self.available():
            return []
        return [
            f"Set {self.config.api_key.sources()} so fit can rank tracks; "
            "without it the queue only reflects freshness and preferences."
        ]

    def cache_material(self, question: Question, text: str) -> str:
        return json.dumps([self.config.model, question_payload(question), text], sort_keys=True)

    def cost(self, input_tokens: int) -> float:
        return input_tokens * self.config.usd_per_million_input_tokens / 1_000_000

    def ask(self, text: str, questions: list[Question]) -> tuple[dict[str, float | None], int]:
        """Return values by question name and the input tokens billed."""
        key = self.config.api_key.read()
        if not key:
            raise JudgeUnavailable(f"No Decisions API key: set {self.config.api_key.sources()}")
        payload = {
            "model": self.config.model,
            "input": text,
            "questions": [question_payload(question) for question in questions],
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
                if response.status_code in (401, 403):
                    raise JudgeUnavailable(
                        f"OpenAI rejected the Decisions API key ({response.status_code}): "
                        f"check {self.config.api_key.sources()}"
                    )
                response.raise_for_status()
                body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise JudgeError(f"Decisions request failed: {error}") from error
        by_name = {question.name: question for question in questions}
        values: dict[str, float | None] = {question.name: None for question in questions}
        for answer in body.get("answers", []):
            question = by_name.get(str(answer.get("name")))
            if question:
                try:
                    values[question.name] = value(question, answer)
                except (KeyError, TypeError, ValueError):
                    values[question.name] = None
        usage = body.get("usage") or {}
        tokens = int(usage.get("input_tokens") or usage.get("total_tokens") or len(text) // 4)
        return values, tokens
