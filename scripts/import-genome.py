#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

from ivcap_client import IVCAP, resolve_dataset
from pydantic import ValidationError

from ivcap_genomics.dataset_loader import NCBI_DATASET_LOADER
from ivcap_genomics.downloads import _human_bytes

logger = logging.getLogger("ivcap_genomics.import_genome")
PROGRESS_LOG_INTERVAL_S = 10.0


def _log_progress(label: str):
    last_reported = {"bytes": -1, "time": 0.0}

    def on_progress(downloaded: int, total: int | None) -> None:
        if downloaded == last_reported["bytes"]:
            return
        now = time.monotonic()
        done = total is not None and downloaded >= total
        if not done and last_reported["bytes"] >= 0 and now - last_reported["time"] < PROGRESS_LOG_INTERVAL_S:
            return
        last_reported["bytes"] = downloaded
        last_reported["time"] = now
        if total:
            logger.info(
                "download progress label=%s downloaded=%s total=%s percent=%.1f%%",
                label,
                _human_bytes(downloaded),
                _human_bytes(total),
                downloaded * 100 / total,
            )
        else:
            logger.info(
                "download progress label=%s downloaded=%s total=unknown",
                label,
                _human_bytes(downloaded),
            )

    return on_progress


class UserInputError(Exception):
    """Raised for user/data problems that should be reported without a traceback."""


def _print_failure(heading: str, detail: str) -> None:
    print(file=sys.stderr)
    print(f"FAILED: {heading}", file=sys.stderr)
    print(detail, file=sys.stderr)


def _load_payload(path: Path) -> dict:
    payload = json.loads(path.read_text())
    if isinstance(payload, dict) and isinstance(payload.get("content"), dict):
        return payload["content"]
    if not isinstance(payload, dict):
        raise UserInputError(f"expected a JSON object in {path}")
    return payload


def _validate_report_entity(payload: dict, entity: str | None) -> None:
    if entity is None:
        return
    for entry in payload.get("entries", []):
        if not isinstance(entry, dict) or entry.get("role") != "genome-report":
            continue
        source = entry.get("original_source")
        accession = source.get("ncbi:accession") if isinstance(source, dict) else None
        if accession and entity != f"urn:sciansa:genome:{accession}":
            raise UserInputError(
                f"entity {entity!r} does not match genome-report accession {accession!r}"
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Resolve and validate a genome dataset JSON file using ivcap_client.DatasetAspect.",
    )
    parser.add_argument("dataset", type=Path, help="Path to a dataset JSON file")
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper())
    args = build_parser().parse_args(argv)
    try:
        payload = _load_payload(args.dataset)
        entity = payload.pop("entity", None)
        if entity is not None and (not isinstance(entity, str) or not entity.startswith("urn:") or not entity.removeprefix("urn:").strip()):
            raise UserInputError("entity must be a non-empty URN")
        _validate_report_entity(payload, entity)
        ivcap_root = Path(os.environ.get("IVCAP_LOCAL_DIR", args.dataset.parent / "ivcap-artifacts"))
        ivcap = IVCAP.local(base_dir=ivcap_root)
        progress_callbacks = {}

        def on_progress(label: str, done: int, total: int | None) -> None:
            callback = progress_callbacks.setdefault(label, _log_progress(label))
            callback(done, total)

        dataset = resolve_dataset(
            payload, ivcap, loaders=[NCBI_DATASET_LOADER], logging=logger,
            progress=on_progress,
        )
        content = dataset.model_dump(by_alias=True, exclude_none=True, mode="json")
        if entity is not None:
            aspect = ivcap.add_aspect(entity, content, schema=dataset.schema_)
            logger.info("created dataset aspect id=%s entity=%s schema=%s", aspect.id, entity, dataset.schema_)
    except FileNotFoundError as exc:
        _print_failure("dataset file not found", str(exc.filename))
        return 1
    except json.JSONDecodeError as exc:
        _print_failure(f"invalid JSON in {args.dataset}", str(exc))
        return 1
    except UserInputError as exc:
        _print_failure(f"dataset import failed for {args.dataset}", str(exc))
        return 1
    except ValueError as exc:
        _print_failure(f"dataset import failed for {args.dataset}", str(exc))
        return 1
    except (TypeError, ValidationError) as exc:
        _print_failure(f"dataset validation failed for {args.dataset}", str(exc))
        return 1

    print(json.dumps(content, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())