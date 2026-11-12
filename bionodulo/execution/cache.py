"""
CacheStore for workflow result caching.

Provides deterministic cache key generation and persistent caching of
node execution results based on parameters, inputs, and upstream cache keys.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from diskcache import Cache as DiskCache

from bionodulo.core.credentials import redact_tree


class CacheStore:
    """Persistent cache store for workflow node execution results.

    Each cached entry stores metadata (key, inputs, params, outputs) in
    diskcache.

    Cache keys are SHA-256 hashes over the node's type, parameters,
    resolved inputs, and upstream cache keys, making them deterministic
    and sensitive to any change in the execution graph.
    """

    def __init__(self, cache_dir: str | Path) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._metadata = DiskCache(str(self.cache_dir / "metadata"))

    def compute_key(
        self,
        *,
        node_type: str,
        params: dict[str, Any],
        inputs: dict[str, Any],
        upstream_keys: dict[str, str | None],
        tool_version: str | None = None,
        hash_mode: str = "fast",
        is_changed: str | None = None,
    ) -> str:
        """Return the cache key for one node execution.

        Equal to building the key from :meth:`fingerprint_inputs`,
        :meth:`normalize_paths` and :meth:`cache_key_for_node`, but every input
        file is fingerprinted once even though it usually appears in both
        *inputs* and *params*. It reads files, so the executor calls it off the
        event loop.
        """
        seen: dict[str, str | None] = {}
        input_fingerprints = self.fingerprint_inputs(inputs, hash_mode, seen=seen)
        param_fingerprints = self.fingerprint_inputs(params, hash_mode, seen=seen)
        return self.cache_key_for_node(
            node_id="",
            node_type=node_type,
            params=self.normalize_paths(params, hash_mode, fingerprints=param_fingerprints),
            inputs=self.normalize_paths(inputs, hash_mode, fingerprints=input_fingerprints),
            upstream_keys=upstream_keys,
            tool_version=tool_version,
            input_fingerprints={
                **{f"in:{k}": v for k, v in input_fingerprints.items()},
                **{f"param:{k}": v for k, v in param_fingerprints.items()},
            },
            is_changed=is_changed,
        )

    def cache_key_for_node(
        self,
        node_id: str,
        node_type: str,
        params: dict[str, Any],
        inputs: dict[str, Any],
        upstream_keys: dict[str, str | None],
        tool_version: str | None = None,
        input_fingerprints: dict[str, Any] | None = None,
        is_changed: str | None = None,
    ) -> str:
        """Generate a deterministic cache key for a node execution.

        The key incorporates:
        - ``node_type`` (so two nodes of different types with the same
          parameters do not collide)
        - ``params`` (sorted JSON)
        - ``inputs`` (sorted JSON of resolved input values)
        - ``upstream_keys`` (sorted mapping of input edge to upstream cache key)
        - ``tool_version`` (the node's declared version, when provided, so a
          node-implementation change invalidates stale results)
        - ``input_fingerprints`` (content fingerprints of input *files*, so the
          cache is content-addressed rather than path-addressed — editing a
          file in place no longer yields a false hit)
        - ``is_changed`` (the value of a node class's own ``IS_CHANGED``, for
          nodes whose result depends on more than their inputs)

        Args:
            node_id: Unique node identifier (for logging, not part of key).
            node_type: The node's type / kind.
            params: Node parameters after defaults have been filled.
            inputs: Resolved input values from upstream nodes.
            upstream_keys: Mapping from input edge name to the cache key of
                the upstream node that produced it (or *None*).
            tool_version: Optional node/tool version string.
            input_fingerprints: Optional mapping of input identifier to a
                content fingerprint (see :meth:`fingerprint_inputs`).
            is_changed: Optional ``IS_CHANGED`` value of the node class.

        Returns:
            A 64-character hex SHA-256 string.
        """
        key_obj: dict[str, Any] = {
            "node_type": node_type,
            "params": _sorted_json(params),
            "inputs": _sorted_json(inputs),
            "upstream_keys": _sorted_json(upstream_keys),
        }
        # Only add the newer fields when present so keys (and unit tests that
        # call this directly without them) stay stable for path-only inputs.
        if tool_version is not None:
            key_obj["tool_version"] = tool_version
        if input_fingerprints:
            key_obj["input_fingerprints"] = _sorted_json(input_fingerprints)
        if is_changed is not None:
            key_obj["is_changed"] = is_changed
        payload = json.dumps(
            key_obj,
            sort_keys=True,
            ensure_ascii=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def fingerprint_inputs(
        values: dict[str, Any] | None,
        mode: str = "fast",
        *,
        seen: dict[str, str | None] | None = None,
    ) -> dict[str, str]:
        """Map any input value that resolves to an existing file to a fingerprint.

        ``mode`` selects the trade-off:
        - ``"fast"`` (default): sampled content hash (size + first/middle/last
          1MB blocks) — content-addressed, path-independent, and fast for any
          file size. Two files with identical content produce identical
          fingerprints regardless of when they were created or where they live,
          so a rerun on a recovered worker hits the cache instead of
          recomputing everything from scratch.
        - ``"strong"``: a SHA-256 of the full file contents — robust against
          sampled collisions, but reads every byte (prohibitive for the large
          files common in bioinformatics).
        - ``"off"``: no fingerprinting (legacy path-only behaviour).

        Nested lists/tuples/dicts are walked so multi-file ports are covered.
        ``seen`` maps a path to its fingerprint (``None`` when it is not a
        readable file) and can be shared across calls so a path is read once.
        """
        if not values or mode == "off":
            return {}

        result: dict[str, str] = {}
        known: dict[str, str | None] = {} if seen is None else seen

        def _fingerprint(path: str) -> str | None:
            try:
                stat = os.stat(path)
            except OSError:
                return None
            if mode == "strong":
                try:
                    digest = hashlib.sha256()
                    with open(path, "rb") as handle:
                        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                            digest.update(chunk)
                    return f"sha256:{digest.hexdigest()}"
                except OSError:
                    return None
            # Sampled content hash: size + three 1MB blocks. Fast for any
            # file size (< 1s for a 467 GB POD5) and content-addressed so
            # recovery from a re-download produces the same fingerprint.
            try:
                digest = hashlib.sha256()
                digest.update(str(stat.st_size).encode("utf-8"))
                block = 1024 * 1024
                with open(path, "rb") as handle:
                    # First block
                    digest.update(handle.read(block))
                    # Middle block
                    handle.seek(max(0, stat.st_size // 2))
                    digest.update(handle.read(block))
                    # Last block
                    handle.seek(max(0, stat.st_size - block))
                    digest.update(handle.read(block))
                return f"sc:{digest.hexdigest()[:24]}"
            except OSError:
                return None

        def _walk(prefix: str, value: Any) -> None:
            if isinstance(value, str):
                # Bound the length so we never stat absurd blobs, and only treat
                # values that are actually existing files as content inputs.
                if value and len(value) < 4096:
                    if value not in known:
                        try:
                            is_file = os.path.isfile(value)
                        except (OSError, ValueError):
                            is_file = False
                        known[value] = _fingerprint(value) if is_file else None
                    fingerprint = known[value]
                    if fingerprint is not None:
                        result[prefix] = fingerprint
            elif isinstance(value, (list, tuple)):
                for index, item in enumerate(value):
                    _walk(f"{prefix}[{index}]", item)
            elif isinstance(value, dict):
                for key, item in value.items():
                    _walk(f"{prefix}.{key}", item)

        for key, value in values.items():
            _walk(str(key), value)
        return result

    @classmethod
    def normalize_paths(
        cls,
        values: dict[str, Any] | None,
        mode: str = "fast",
        *,
        fingerprints: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Return a copy of *values* with existing-file paths replaced by fingerprints.

        Cache keys must be path-independent so a rerun in a fresh run directory
        still hits entries written by an earlier run: two inputs with identical
        file *contents* (in ``fast`` mode: the same size and the same sampled
        blocks) key the same even when the producing run stored them at
        different absolute paths. Non-file values (sequences, JSON blobs,
        numbers) are copied unchanged. With ``mode == 'off'`` the input is
        returned as-is (legacy path-keyed behaviour). Pass *fingerprints* (the
        :meth:`fingerprint_inputs` result for the same *values*) to avoid
        reading the files again.
        """
        if not values or mode == "off":
            return dict(values) if values else {}
        if fingerprints is None:
            fingerprints = cls.fingerprint_inputs(values, mode)

        def _convert(prefix: str, value: Any) -> Any:
            if isinstance(value, str):
                fp = fingerprints.get(prefix)
                return fp if fp is not None else value
            if isinstance(value, (list, tuple)):
                return [_convert(f"{prefix}[{i}]", item) for i, item in enumerate(value)]
            if isinstance(value, dict):
                return {k: _convert(f"{prefix}.{k}", item) for k, item in value.items()}
            return value

        return {key: _convert(str(key), value) for key, value in values.items()}

    @staticmethod
    def marker_outputs_exist(outputs: dict[str, Any]) -> bool:
        """Return True when every absolute file path in *outputs* still exists.

        Cache markers record output paths from the run that produced them. With
        content-addressed (path-independent) keys a later run may hit such an
        entry after the old run directory was deleted; replaying those paths
        would hand downstream nodes dangling references. Non-path values
        (numbers, inline JSON, relative names) are ignored.
        """
        def _walk(value: Any) -> bool:
            if isinstance(value, str):
                if value and len(value) < 4096 and os.path.isabs(value):
                    try:
                        return os.path.exists(value)
                    except (OSError, ValueError):
                        return False
                return True
            if isinstance(value, (list, tuple)):
                return all(_walk(item) for item in value)
            if isinstance(value, dict):
                return all(_walk(item) for item in value.values())
            return True

        return all(_walk(value) for value in outputs.values())

    def is_hit(self, cache_key: str) -> bool:
        """Return *True* if a usable cached result exists for *cache_key*."""
        return self.read_marker(cache_key) is not None

    def lookup(self, cache_key: str) -> dict[str, Any] | None:
        """Return the usable marker for *cache_key*, or *None* on a miss."""
        return self.read_marker(cache_key)

    def read_marker(self, cache_key: str) -> dict[str, Any] | None:
        """Return the cached metadata for *cache_key*, or *None*.

        Content-addressed keys make cross-run hits possible long after the run
        directory that produced an entry is gone; replaying such a hit hands
        downstream nodes dangling paths (seen live when old run dirs were
        reclaimed). A marker whose recorded outputs vanished is treated as a
        miss and deleted.
        """
        marker = self._metadata.get(cache_key, default=None)
        if not isinstance(marker, dict):
            return None
        outputs = marker.get("outputs")
        if isinstance(outputs, dict) and not self.marker_outputs_exist(outputs):
            self._metadata.delete(cache_key)
            return None
        return marker

    def write_marker(
        self,
        cache_key: str,
        outputs: dict[str, Any],
        params: dict[str, Any] | None = None,
        inputs: dict[str, Any] | None = None,
        upstream_keys: dict[str, str | None] | None = None,
        inactive_outputs: list[str] | None = None,
        skip_downstream: list[str] | None = None,
    ) -> None:
        """Write metadata marker for a successful node execution.

        Args:
            cache_key: The cache key returned by :meth:`cache_key_for_node`.
            outputs: Mapping of output port names to final file paths / values.
            params: Node parameters (stored for provenance).
            inputs: Resolved inputs (stored for provenance).
            upstream_keys: Upstream cache keys (stored for provenance).
            inactive_outputs: Flow-control output ports that should not execute downstream branches.
            skip_downstream: Downstream node IDs that should be skipped when this cached result is reused.
        """
        marker = {
            "cache_key": cache_key,
            "outputs": outputs,
            "params": redact_tree(params or {}),
            "inputs": redact_tree(inputs or {}),
            "upstream_keys": upstream_keys or {},
        }
        if inactive_outputs is not None:
            marker["inactive_outputs"] = inactive_outputs
        if skip_downstream is not None:
            marker["skip_downstream"] = skip_downstream
        self._metadata.set(cache_key, marker)

    def clear(self) -> int:
        """Remove cache-owned metadata without touching unrelated files."""
        return int(self._metadata.clear() or 0)

    def close(self) -> None:
        """Close the disk-backed metadata store."""
        self._metadata.close()


def _sorted_json(obj: Any) -> Any:
    """Recursively sort dicts so that JSON serialization is deterministic."""
    if isinstance(obj, dict):
        return {k: _sorted_json(v) for k, v in sorted(obj.items())}
    if isinstance(obj, list):
        return [_sorted_json(v) for v in obj]
    return obj
