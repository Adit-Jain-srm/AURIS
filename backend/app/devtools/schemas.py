"""Write the published JSON Schemas (the Sprint 0 data and fixture contracts) to disk.

    python -m app.devtools.schemas            # writes ../Docs/contracts/schemas/

`tests/test_schemas.py` keeps the committed copies in step with the code, so they cannot go
stale: change a model, then run this and commit the result.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_DIR = Path(__file__).resolve().parents[3] / "Docs" / "contracts" / "schemas"


def published() -> dict[str, dict[str, Any]]:
    """File name -> JSON Schema, for every contract that crosses a boundary."""
    from app.extraction.contract import json_schemas
    from app.extraction.evaluate import GoldKey
    from app.extraction.fallback import ReplayFile, response_schema

    contract = json_schemas()
    return {
        # what each extraction worker returns (checkpointed, then aggregated)
        "worker_output.schema.json": contract["worker_output"],
        "candidate.schema.json": contract["candidate"],
        # the strict answer format asked of the vision model, and recorded readings for replay
        "vision_response.schema.json": response_schema(),
        "vision_replay.schema.json": ReplayFile.model_json_schema(),
        # hand-checked answer keys (fixtures/*/labels/, data/gold/)
        "gold_key.schema.json": GoldKey.model_json_schema(),
    }


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def write(directory: Path = DEFAULT_DIR) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for name, schema in published().items():
        path = directory / name
        path.write_text(render(schema), encoding="utf-8")
        written.append(path)
    return written


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) > 1 or (args and args[0].startswith("-")):
        sys.exit("usage: python -m app.devtools.schemas [OUT_DIR]")
    for path in write(Path(args[0]) if args else DEFAULT_DIR):
        print(path)
