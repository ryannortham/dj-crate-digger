#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib import error, request


def expand_path(value: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(value)))


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_bifrost_base_url(config_path: Path) -> str:
    config = load_json(config_path)
    base_url = config.get("base_url")
    if not isinstance(base_url, str) or not base_url:
        raise ValueError(f"Missing or invalid base_url in {config_path}")
    return base_url.rstrip("/")


def build_models_url(base_url: str) -> str:
    return f"{base_url}/v1/models"


def fetch_models(url: str, api_key: str, timeout_seconds: float) -> list[dict[str, Any]]:
    req = request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
    with request.urlopen(req, timeout=timeout_seconds) as response:
        payload = json.loads(response.read().decode("utf-8"))
    data = payload.get("data")
    if not isinstance(data, list):
        raise ValueError(f"Unexpected response shape from {url}: missing list 'data'")
    return [item for item in data if isinstance(item, dict)]


def apply_overrides(
    model: dict[str, Any],
    overrides: dict[str, dict[str, Any]],
    default_context_window: int,
    default_max_tokens: int,
) -> dict[str, Any]:
    model_id = model["id"]
    override = overrides.get(model_id, {})
    return {
        "id": model_id,
        "context_window": int(override.get("context_window", default_context_window)),
        "max_tokens": int(override.get("max_tokens", default_max_tokens)),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Generate a Codex model_catalog.json from the configured Bifrost "
            "model endpoint."
        )
    )
    parser.add_argument(
        "--bifrost-config",
        default="~/.bifrost/config.json",
        help="Path to Bifrost config.json",
    )
    parser.add_argument(
        "--output",
        default="~/.codex/model_catalog.json",
        help="Destination for the generated Codex model catalog JSON",
    )
    parser.add_argument(
        "--env-key",
        default="OPENAI_API_KEY",
        help="Environment variable containing the gateway API key",
    )
    parser.add_argument(
        "--default-context-window",
        type=int,
        default=131072,
        help="Fallback context_window for models without explicit metadata",
    )
    parser.add_argument(
        "--default-max-tokens",
        type=int,
        default=131072,
        help="Fallback max_tokens for models without explicit metadata",
    )
    parser.add_argument(
        "--only-prefix",
        action="append",
        default=[],
        help="Keep only models whose ids start with this prefix. Repeatable.",
    )
    parser.add_argument(
        "--overrides",
        help=(
            "Optional JSON file mapping model ids to explicit settings, "
            'for example {"azure/gpt-5.4":{"context_window":258400,"max_tokens":32768}}'
        ),
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=15.0,
        help="HTTP timeout for the model list request",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print the generated JSON to stdout instead of writing a file",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    api_key = os.environ.get(args.env_key)
    if not api_key:
        print(f"Missing required environment variable: {args.env_key}", file=sys.stderr)
        return 1

    bifrost_config = expand_path(args.bifrost_config)
    output_path = expand_path(args.output)

    try:
        base_url = load_bifrost_base_url(bifrost_config)
        models_url = build_models_url(base_url)
        models = fetch_models(models_url, api_key, args.timeout_seconds)
        overrides = load_json(expand_path(args.overrides)) if args.overrides else {}
        if not isinstance(overrides, dict):
            raise ValueError("Overrides file must be a JSON object keyed by model id")
    except FileNotFoundError as exc:
        print(f"File not found: {exc.filename}", file=sys.stderr)
        return 1
    except error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"Request failed: HTTP {exc.code}: {body}", file=sys.stderr)
        return 1
    except error.URLError as exc:
        print(f"Request failed: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    filtered_models = []
    for model in models:
        model_id = model.get("id")
        if not isinstance(model_id, str) or not model_id:
            continue
        if args.only_prefix and not any(model_id.startswith(prefix) for prefix in args.only_prefix):
            continue
        filtered_models.append({"id": model_id})

    filtered_models.sort(key=lambda item: item["id"])
    catalog = {
        "models": [
            apply_overrides(
                model,
                overrides,
                args.default_context_window,
                args.default_max_tokens,
            )
            for model in filtered_models
        ]
    }
    rendered = json.dumps(catalog, indent=2, sort_keys=True) + "\n"

    if args.stdout:
        sys.stdout.write(rendered)
        return 0

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered, encoding="utf-8")
    print(f"Wrote {len(catalog['models'])} models to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
