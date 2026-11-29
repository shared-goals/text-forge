#!/usr/bin/env python3
"""Apply MentalModels.yaml to a Hindsight bank: create missing mental models.

A mental model is a saved reflect response: on creation Hindsight runs a
reflect over source_query and stores the result (answer hierarchy:
mental models -> observations -> raw facts). Content is generated from the
bank's facts — the API has no deterministic content upload.

Idempotent: existing ids are skipped (update/delete are separate decisions
made via the wtd-memory skill, not this script).

YAML service fields (related_canons, anchors) serve author review and
wtd-refactor; they are never sent to the API.

Preview by default; --yes applies.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import yaml
from hindsight_common import request_json

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SERVICE_FIELDS = ("related_canons", "anchors")


def load_models(path: Path) -> list[dict[str, Any]]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    models = doc.get("models") or []
    if not isinstance(models, list):
        raise TypeError(f"{path}: 'models' must be a list")
    seen: set[str] = set()
    for m in models:
        mid = m.get("id")
        if not mid or not ID_RE.match(str(mid)):
            raise ValueError(f"{path}: invalid model id {mid!r} (lowercase-hyphen)")
        if mid in seen:
            raise ValueError(f"{path}: duplicate model id {mid!r}")
        seen.add(mid)
        if not m.get("name"):
            raise ValueError(f"{path}: model {mid!r} missing name")
        if not m.get("source_query"):
            raise ValueError(f"{path}: model {mid!r} missing source_query")
    return models


def build_payload(model: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "id": model["id"],
        "name": model["name"],
        "source_query": model["source_query"],
        "tags": model.get("tags") or [],
        "max_tokens": model.get("max_tokens"),
    }
    return {k: v for k, v in payload.items() if v is not None}


def existing_model_ids(api_url: str, bank: str) -> set[str]:
    page = request_json(api_url, "GET", f"/v1/default/banks/{bank}/mental-models")
    return {m["id"] for m in page.get("items") or []}


def select_to_create(
    models: list[dict[str, Any]], existing_ids: set[str]
) -> list[dict[str, Any]]:
    return [m for m in models if m["id"] not in existing_ids]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--api-url", default="http://localhost:8889")
    ap.add_argument("--bank", default="hermes")
    ap.add_argument("--models", type=Path, default=Path("MentalModels.yaml"))
    ap.add_argument("--yes", action="store_true", help="apply (default: preview)")
    args = ap.parse_args()

    models = load_models(args.models)
    existing = existing_model_ids(args.api_url, args.bank)
    todo = select_to_create(models, existing)

    print(f"bank: {args.bank} @ {args.api_url}")
    print(f"models in YAML: {len(models)}, existing: {len(existing)}, to create: {len(todo)}")
    for m in todo:
        tags = ", ".join(m.get("tags") or [])
        print(f"  + {m['id']}: {m['name']} [{tags}]")
    for m in models:
        if m["id"] in existing:
            print(f"  = {m['id']}: exists, skipped")

    if not todo:
        print("\nNothing to create.")
        return 0
    if not args.yes:
        print("\nPREVIEW (nothing sent). Re-run with --yes to create.")
        return 0

    for m in todo:
        created = request_json(
            args.api_url,
            "POST",
            f"/v1/default/banks/{args.bank}/mental-models",
            build_payload(m),
        )
        print(f"created {m['id']}: {str(created.get('id') or '')[:60]}")
    print(f"\nCreated {len(todo)} mental models (reflect runs in background).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())