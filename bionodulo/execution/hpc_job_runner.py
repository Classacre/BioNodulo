"""Execute one serialized BioNodulo workflow inside an HPC batch job."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from bionodulo.execution.headless import build_executor


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--run-id", required=True)
    return parser


async def _execute(args: argparse.Namespace) -> dict[str, Any]:
    workflow = json.loads(Path(args.workflow).read_text(encoding="utf-8"))
    if not isinstance(workflow, dict):
        raise ValueError("HPC workflow payload must be a JSON object")
    workspace = Path(args.workspace)
    # The cache stays in the job's workspace, where the job writes everything
    # else. The settings may name another project root (BIONODULO_PROJECT_ROOT
    # in the job's environment), which would otherwise take the cache with it.
    executor = build_executor(workspace, cache_dir=workspace / "cache")
    try:
        return await executor.execute(run_id=str(args.run_id), workflow=workflow)
    finally:
        executor.cache.close()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    result = asyncio.run(_execute(args))
    result_path = Path(args.result)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(result, indent=2, sort_keys=True, default=str), encoding="utf-8")
    return 0 if result.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
