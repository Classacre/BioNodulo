"""Aggregate a completed design-campaign run tree into one table + totals."""

from __future__ import annotations

import csv
import functools
import json
import math
import os
import re
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from bionodulo.execution.engine.artifacts import PASS_RECORD, recorded_passes

from .adapter import MLDesignNode, node_output_dir, read_table, write_json_file

OPTIMIZER_DIR = "group_relative_optimizer"
# Where a loop, a Parallel For and a Try/Catch keep the folders of their passes and branches.
PASS_FOLDERS = frozenset({"iterations", "parallel", "try_catch"})
ELITE_METRICS = ("best_composite", "mean", "improvement_vs_prev")


def _step_of(folder: str) -> str:
    """The step that works in *folder*: the engine names its second, third and later folder ``<step>-run2`` and so on."""
    return re.sub(r"-run\d+$", "", folder)


def _recorded_steps(folder: Path) -> tuple[dict[str, Any], set[str]]:
    """The steps in the record of the run in *folder*, and the ids of those that did not run in it."""
    try:
        record = json.loads((folder / "run_metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, set()
    steps = record.get("nodes") if isinstance(record, dict) else None
    if not isinstance(steps, dict):
        return {}, set()
    skipped = record.get("skipped_nodes")
    not_run = {str(step) for step in (skipped if isinstance(skipped, list) else ())}
    not_run |= {step for step, entry in steps.items() if isinstance(entry, dict) and entry.get("status") == "skipped_cancelled"}
    return steps, not_run


def _last_folders(place: Path, folders: list[str]) -> list[str]:
    """Those of *folders*, in the folder *place* of a run or a loop pass, that no step left for a later one.

    A step that is tried again works beside its older folder when a stored
    result still uses the files there. The run's record names the folder a
    step last worked in, and the steps the last attempt skipped: a folder of
    theirs is from an attempt before it. Where nothing is recorded, as in a
    loop pass under way, the folder with the highest number is the last one.
    """
    steps, not_run = _recorded_steps(place)
    last = {step: str(entry.get("folder") or step) for step, entry in steps.items() if isinstance(entry, dict)}
    if not steps:
        for folder in sorted(folders, key=lambda name: int(name[len(_step_of(name)) + 4 :] or 1)):
            last[_step_of(folder)] = folder

    def counts(folder: str) -> bool:
        # A step can have an id of its own that reads like the second folder of another one.
        step = folder if folder in steps or folder in not_run else _step_of(folder)
        return step not in not_run and last.get(step, folder) == folder

    return [folder for folder in folders if counts(folder)]


@functools.lru_cache(maxsize=256)
def _read_passes(control_dir: Path, _size: int, _changed: int) -> dict[str, dict[str, str] | None] | None:
    return recorded_passes(control_dir)


def _passes(control_dir: Path) -> dict[str, dict[str, str] | None] | None:
    """The recorded passes of a loop, Parallel For or Try/Catch, read once for as long as the record stays as it is."""
    try:
        info = (control_dir / PASS_RECORD).stat()
    except OSError:
        return None
    return _read_passes(control_dir, info.st_size, info.st_mtime_ns)


def _folders_that_count(place: Path, folders: list[str], *, holds_steps: bool = False) -> list[str]:
    """Those of *folders* in *place* that belong to the last attempt of what works there.

    An attempt that failed leaves its folders beside those of the next one.
    In the folder with the passes of a loop the loop's record says which of
    them the last attempt made, and in a pass which folder each step worked
    in. A run without such records shows every pass. *holds_steps* says that
    steps work in *place* although its name does not tell.
    """
    if place.name in PASS_FOLDERS:
        passes = _passes(place.parent)
        if passes is not None:
            return [folder for folder in folders if f"{place.name}/{folder}" in passes]
    if place.parent.name in PASS_FOLDERS:
        steps = (_passes(place.parent.parent) or {}).get(f"{place.parent.name}/{place.name}")
        if steps is not None:
            return [folder for folder in folders if folder in steps.values()]
        holds_steps = True
    return _last_folders(place, folders) if holds_steps else folders


def _optional_number(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    number = float(value)
    return f"{number:.6f}" if math.isfinite(number) else ""


class CampaignResultsBuilderNode(MLDesignNode):
    """Collect per-iteration optimizer, policy, and evaluator rows from a run tree."""

    NODE_ID = "campaign_results_builder"
    DISPLAY_NAME = "Campaign Results Builder"
    DESCRIPTION = (
        "Walks a completed design-campaign run directory, scanning '<run_dir>/**/"
        "iterations/NNNN/' recursively. For each iteration directory it emits: the "
        "relative subgraph path (the branch holding the 'iterations' folder) and "
        "iteration number; best_composite, mean, and improvement_vs_prev from any "
        "group_relative_optimizer elites.json (falling back to the composite of the "
        "best_so_far/best.json argmax tracker when a loop has no optimizer, e.g. "
        "random-search baselines); mean Shannon entropy (natural log) over the "
        "codon->probability positions of policy_table.json; and the mean of every "
        "numeric score column of each evaluator TSV/CSV table found in the same "
        "iteration (grouped per file basename). Output is a long-format "
        "campaign_results.csv (subgraph, iteration, evaluator, metric, value), "
        "summary.json totals, and a per_subgraph.tsv with one row per loop branch "
        "(iterations, best composite overall/final, best id, and the final best "
        "candidate's raw per-objective scores best_scores_1..best_scores_6) for "
        "paired method comparisons. Empty run_dir resolves to the executor's "
        "runs/<run_id> root so a master-level node can scan every phase subgraph in "
        "one pass; the 'after' list input is a completion barrier for provenance. "
        "Pure stdlib globbing; empty trees are an error."
    )
    SEARCH_ALIASES = [
        "campaign results",
        "run summary",
        "sweep aggregation",
        "elites",
        "policy entropy",
        "iteration log",
    ]
    RETURN_TYPES = ("CSV", "JSON", "TSV")
    RETURN_NAMES = ("results", "summary", "per_subgraph")
    EXECUTOR_CACHE_POLICY = "always_run"
    N_SCORE_COLUMNS = 6

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {},
            "optional": {
                "run_dir": (
                    "STRING",
                    {"default": "", "description": "Completed campaign run directory; empty uses the executor's runs/<run_id> root"},
                ),
                "after": (
                    "LIST",
                    {
                        "default": [],
                        "description": "Completion barrier: subgraph_dir outputs of phases this scan must run after (recorded as provenance)",
                    },
                ),
            },
            "hidden": {},
        }

    async def run(self, **kwargs: Any) -> tuple[str, str, str]:
        context = kwargs.pop("context", None)
        validation = self.VALIDATE_INPUTS(kwargs)
        if validation is not True:
            raise ValueError(str(validation))
        run_dir_text = str(kwargs.get("run_dir", "") or "").strip()
        if run_dir_text:
            run_dir = Path(run_dir_text).expanduser()
        else:
            workspace = Path(getattr(context, "workspace_dir", "") or ".")
            run_id = str(getattr(context, "run_id", "") or "")
            if not run_id:
                raise ValueError("Input 'run_dir' is required when the node runs outside an execution context")
            executor: Any = getattr(context, "executor", None)
            run_dir = (
                executor.folder_of_run(run_id) if hasattr(executor, "folder_of_run") else workspace / "runs" / run_id
            )
        if not run_dir.is_dir():
            raise ValueError(f"Input 'run_dir' is not an existing directory: {run_dir}")

        rows: list[dict[str, Any]] = []
        iterations_by_subgraph: dict[str, set[int]] = {}
        best_by_iteration: dict[tuple[str, int], float] = {}
        best_record_by_subgraph: dict[str, dict[str, Any]] = {}
        for iteration_dir in self._iteration_dirs(run_dir):
            branch = iteration_dir.parent.parent
            subgraph = branch.relative_to(run_dir).as_posix()
            iteration = int(iteration_dir.name)
            iterations_by_subgraph.setdefault(subgraph, set()).add(iteration)
            for metric, value in self._optimizer_metrics(iteration_dir):
                rows.append(self._row(subgraph, iteration, "elites", metric, value))
                if metric == "best_composite" and value is not None:
                    best_by_iteration.setdefault((subgraph, iteration), float(value))
            for metric, value in self._best_so_far_metrics(iteration_dir):
                rows.append(self._row(subgraph, iteration, "best_so_far", metric, value))
                if metric == "composite" and value is not None:
                    best_by_iteration.setdefault((subgraph, iteration), float(value))
            best_payload = self._best_payload(iteration_dir)
            if best_payload is not None:
                # Iteration dirs arrive in ascending order; the last write wins so
                # best_id/best_scores_* reflect the loop's final argmax.
                best_record_by_subgraph[subgraph] = best_payload
            entropy = self._policy_entropy(iteration_dir)
            if entropy is not None:
                rows.append(self._row(subgraph, iteration, "policy_table", "mean_entropy", entropy))
            for evaluator, metric, value in self._evaluator_metrics(iteration_dir):
                rows.append(self._row(subgraph, iteration, evaluator, metric, value))

        if not rows:
            raise ValueError(f"No iterations/NNNN content found under run_dir: {run_dir}")

        subgraphs = []
        for subgraph in sorted(iterations_by_subgraph):
            best_composites = [
                best_by_iteration[(subgraph, iteration)]
                for iteration in sorted(iterations_by_subgraph[subgraph])
                if (subgraph, iteration) in best_by_iteration
            ]
            subgraphs.append(
                {
                    "subgraph": subgraph,
                    "iterations": sorted(iterations_by_subgraph[subgraph]),
                    "best_composite_overall": max(best_composites) if best_composites else None,
                    "best_composite_final": best_composites[-1] if best_composites else None,
                }
            )
        after = kwargs.get("after")
        after_paths = [str(item) for item in after] if isinstance(after, (list, tuple)) else []
        summary = {
            "run_dir": str(run_dir),
            "after": after_paths,
            "n_subgraphs": len(subgraphs),
            "n_iterations": sum(len(entry["iterations"]) for entry in subgraphs),
            "n_rows": len(rows),
            "subgraphs": subgraphs,
        }

        output_dir = node_output_dir(self, context)
        results_path = output_dir / "campaign_results.csv"
        summary_path = output_dir / "summary.json"
        per_subgraph_path = output_dir / "per_subgraph.tsv"
        self._write_csv(results_path, rows)
        write_json_file(summary_path, summary)
        self._write_per_subgraph(per_subgraph_path, subgraphs, best_record_by_subgraph)
        return (str(results_path), str(summary_path), str(per_subgraph_path))

    @staticmethod
    def _row(subgraph: str, iteration: int, evaluator: str, metric: str, value: Any) -> dict[str, Any]:
        return {
            "subgraph": subgraph,
            "iteration": iteration,
            "evaluator": evaluator,
            "metric": metric,
            "value": None if value is None else float(value),
        }

    @staticmethod
    def _iteration_dirs(run_dir: Path) -> list[Path]:
        """The folder of every loop pass below *run_dir* that belongs to the last attempt of its loop."""
        found: list[Path] = []
        for current, folders, names in os.walk(run_dir):
            place = Path(current)
            folders[:] = _folders_that_count(place, folders, holds_steps="run_metadata.json" in names)
            if place.name == "iterations" and place != run_dir:
                found.extend(place / folder for folder in folders if folder.isdigit())
        return sorted(found, key=lambda path: (path.parent.parent.relative_to(run_dir).as_posix(), int(path.name)))

    @staticmethod
    def _files(iteration_dir: Path, *patterns: str) -> list[Path]:
        """The files below *iteration_dir* that match, each step's from the folder it last worked in only."""
        found: list[Path] = []
        for current, folders, names in os.walk(iteration_dir):
            place = Path(current)
            # Steps work in the pass itself, in the run of a subgraph, and in the passes and branches below it.
            holds_steps = place == iteration_dir or "run_metadata.json" in names
            folders[:] = _folders_that_count(place, folders, holds_steps=holds_steps)
            found.extend(place / name for name in names if any(fnmatchcase(name, pattern) for pattern in patterns))
        return sorted(path for path in found if path.is_file())

    @staticmethod
    def _optimizer_metrics(iteration_dir: Path) -> list[tuple[str, Any]]:
        for path in CampaignResultsBuilderNode._files(iteration_dir, "elites.json"):
            if _step_of(path.parent.name) != OPTIMIZER_DIR:
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
            stats = payload.get("stats", {}) if isinstance(payload, dict) else {}
            return [(metric, stats.get(metric)) for metric in ELITE_METRICS]
        # Fully-replayed iterations materialise no files: the executor leaves
        # replay.json pointers at the original outputs instead. Follow the
        # optimizer's pointer when the direct scan finds nothing.
        pointed = CampaignResultsBuilderNode._replay_pointed(
            iteration_dir, OPTIMIZER_DIR, "elites.json"
        )
        if pointed is not None:
            try:
                payload = json.loads(pointed.read_text(encoding="utf-8"))
                stats = payload.get("stats", {}) if isinstance(payload, dict) else {}
                return [(metric, stats.get(metric)) for metric in ELITE_METRICS]
            except (json.JSONDecodeError, OSError):
                return []
        return []

    @staticmethod
    def _replay_pointed(iteration_dir: Path, node_name: str, filename: str) -> Path | None:
        """Resolve an output file through the replay pointer of *node_name*.

        Cache-hit nodes write ``<node_dir>/replay.json`` mapping output port
        names to the original run's file paths. Returns the pointed-to path
        when the pointer exists and the target file is still readable.
        """
        pointers = CampaignResultsBuilderNode._files(iteration_dir, "replay.json")
        pointer = next(
            (path for path in pointers if path.parent.parent == iteration_dir and _step_of(path.parent.name) == node_name),
            None,
        )
        if pointer is None:
            return None
        try:
            payload = json.loads(pointer.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        outputs = payload.get("outputs", {}) if isinstance(payload, dict) else {}
        for value in outputs.values() if isinstance(outputs, dict) else []:
            if not isinstance(value, str):
                continue
            candidate = Path(value)
            if candidate.name == filename and candidate.is_file():
                return candidate
        return None

    @staticmethod
    def _best_payload(iteration_dir: Path) -> dict[str, Any] | None:
        """Final best record for a branch: best_so_far best.json preferred (it keeps raw per_objective)."""
        records = CampaignResultsBuilderNode._files(iteration_dir, "best.json")
        for path in records:
            if _step_of(path.parent.name) != "best_so_far":
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return None
            return payload if isinstance(payload, dict) else None
        for path in records:
            if _step_of(path.parent.name) != OPTIMIZER_DIR:
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return None
            return payload if isinstance(payload, dict) else None
        # Replay fallback for fully-cached branches (see _optimizer_metrics).
        for node_name in ("best_so_far", OPTIMIZER_DIR):
            pointed = CampaignResultsBuilderNode._replay_pointed(
                iteration_dir, node_name, "best.json"
            )
            if pointed is not None:
                try:
                    payload = json.loads(pointed.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
                if isinstance(payload, dict):
                    return payload
        return None

    @staticmethod
    def _best_so_far_metrics(iteration_dir: Path) -> list[tuple[str, Any]]:
        payload = CampaignResultsBuilderNode._best_payload(iteration_dir)
        if payload is None or not isinstance(payload.get("composite"), (int, float)):
            return []
        return [("composite", float(payload["composite"]))]

    @classmethod
    def _write_per_subgraph(
        cls,
        path: Path,
        subgraphs: list[dict[str, Any]],
        best_records: dict[str, dict[str, Any]],
    ) -> None:
        fieldnames = [
            "subgraph",
            "n_iterations",
            "best_composite_overall",
            "best_composite_final",
            "best_id",
            "best_cds",
            *[f"best_scores_{index}" for index in range(1, cls.N_SCORE_COLUMNS + 1)],
        ]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(fieldnames)
            for entry in subgraphs:
                record = best_records.get(entry["subgraph"], {})
                per_objective = record.get("per_objective", {}) if isinstance(record.get("per_objective"), dict) else {}
                scores = [
                    per_objective.get(f"scores_{index}") for index in range(1, cls.N_SCORE_COLUMNS + 1)
                ]
                # best_cds rides the best record when the loop's sampler table
                # is wired into best_so_far; downstream FASTA export of the
                # winning designs reads this column.
                writer.writerow(
                    [
                        entry["subgraph"],
                        len(entry["iterations"]),
                        _optional_number(entry["best_composite_overall"]),
                        _optional_number(entry["best_composite_final"]),
                        str(record.get("id", "") or ""),
                        str(record.get("best_cds", "") or ""),
                        *[_optional_number(value) for value in scores],
                    ]
                )

    @staticmethod
    def _policy_entropy(iteration_dir: Path) -> float | None:
        for path in CampaignResultsBuilderNode._files(iteration_dir, "policy_table.json"):
            if _step_of(path.parent.name) != OPTIMIZER_DIR:
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
            positions = payload.get("positions", {}) if isinstance(payload, dict) else {}
            if not isinstance(positions, dict) or not positions:
                return None
            entropies: list[float] = []
            for distribution in positions.values():
                if not isinstance(distribution, dict):
                    continue
                weights = [float(weight) for weight in distribution.values() if isinstance(weight, (int, float)) and weight > 0]
                total = sum(weights)
                if total <= 0:
                    continue
                entropies.append(-sum(probability * math.log(probability) for probability in (weight / total for weight in weights)))
            return sum(entropies) / len(entropies) if entropies else None
        return None

    @staticmethod
    def _evaluator_metrics(iteration_dir: Path) -> list[tuple[str, str, float]]:
        outputs: list[tuple[str, str, float]] = []
        for path in CampaignResultsBuilderNode._files(iteration_dir, "*.tsv", "*.csv"):
            if OPTIMIZER_DIR in map(_step_of, path.relative_to(iteration_dir).parts):
                continue
            try:
                fieldnames, table_rows = read_table(path)
            except ValueError:
                continue
            for column in fieldnames:
                values: list[float] = []
                for row in table_rows:
                    try:
                        number = float(str(row.get(column, "")).strip())
                    except ValueError:
                        values = []
                        break
                    if not math.isfinite(number):
                        values = []
                        break
                    values.append(number)
                if values:
                    outputs.append((path.stem, column, sum(values) / len(values)))
        return outputs

    @staticmethod
    def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
        fieldnames = ["subgraph", "iteration", "evaluator", "metric", "value"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(fieldnames)
            for row in rows:
                value = row["value"]
                writer.writerow(
                    [
                        row["subgraph"],
                        row["iteration"],
                        row["evaluator"],
                        row["metric"],
                        "" if value is None else f"{value:.6f}",
                    ]
                )
