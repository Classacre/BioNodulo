"""Generated, searchable bio.tools definitions; metadata is never an execution contract.

Every verified source record becomes one stable node, with no per-tool Python or
name-based identity guesses. SQLite keeps the whole catalog off the startup path.
"""
from __future__ import annotations

import hashlib
import gzip
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import threading
import zlib
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar, TypeVar
from urllib.parse import quote

from bionodulo.nodes.base import BaseNode

_T = TypeVar("_T")

DEFAULT_CATALOG = Path(__file__).parent / "generated" / "biotools_catalog.sqlite.gz"
NODE_ID_PATTERN = re.compile(r"biotools_[a-f0-9]{32}\Z")
EXECUTION_BLOCKER = "No verified executable interface and pinned runtime are bound to this registry definition."


class RegistryCatalogError(ValueError):
    """The generated catalog is unavailable or inconsistent."""


class RegistryExecutionUnavailable(ValueError):
    """A registry description cannot be executed as a command."""


def generated_node_id(accession: str) -> str:
    return "biotools_" + hashlib.sha256(accession.casefold().encode("utf-8")).hexdigest()[:32]


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _terms(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return sorted({str(item["term"]) for item in value if isinstance(item, dict) and item.get("term")})


def generate_definition(record: dict[str, Any], snapshot_sha256: str) -> dict[str, Any]:
    """Retain all annotations without inventing ports, commands, or dependencies."""
    from bionodulo.nodes.generation.discovery import discover_record

    discovery = discover_record(record)
    accession = record["biotoolsID"]
    operations = sorted({
        term for function in record.get("function", []) if isinstance(function, dict)
        for term in _terms(function.get("operation", []))
    })
    return {
        "node_id": generated_node_id(accession), "accession": accession,
        "name": str(record.get("name") or accession), "description": str(record.get("description") or ""),
        "tool_types": sorted(str(item) for item in record.get("toolType", []) if isinstance(item, str)),
        "topics": _terms(record.get("topic", [])), "operations": operations,
        "execution_status": "definition_only", "blockers": [EXECUTION_BLOCKER],
        "reference_url": "https://bio.tools/" + quote(accession, safe=""),
        "source_snapshot_sha256": snapshot_sha256,
        "source_record_sha256": hashlib.sha256(_canonical(record)).hexdigest(),
        "source_candidates": discovery["source_candidates"], "gap_states": discovery["gap_states"],
        "source_record": record,
    }


def generate_catalog(snapshot: Path, manifest_path: Path, destination: Path) -> dict[str, Any]:
    """Publish only after the complete input digest, denominator and IDs verify."""
    from bionodulo.nodes.generation.discovery import _verified_records

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise RegistryCatalogError("snapshot manifest must be an object")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".registry-catalog-", suffix=".sqlite", dir=destination.parent)
    os.close(fd)
    staging = Path(name)
    try:
        with closing(sqlite3.connect(staging)) as db:
            db.executescript("""
                CREATE TABLE catalog_metadata (value TEXT NOT NULL);
                CREATE TABLE definitions (
                    node_id TEXT PRIMARY KEY, accession TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL, search_text TEXT NOT NULL, definition BLOB NOT NULL
                );
                CREATE INDEX definitions_name ON definitions(name, node_id);
            """)
            count = 0
            for record in _verified_records(snapshot, manifest):
                definition = generate_definition(record, manifest["sha256"])
                searchable = " ".join([
                    definition["accession"], definition["name"], definition["description"],
                    *definition["tool_types"], *definition["topics"], *definition["operations"],
                ]).casefold()
                db.execute("INSERT INTO definitions VALUES (?, ?, ?, ?, ?)", (
                    definition["node_id"], definition["accession"].casefold(),
                    definition["name"].casefold(), searchable, zlib.compress(_canonical(definition), level=9),
                ))
                count += 1
            # Hash in stable ID order, independent of registry pagination order.
            digest = hashlib.sha256()
            for (blob,) in db.execute("SELECT definition FROM definitions ORDER BY node_id"):
                digest.update(zlib.decompress(blob) + b"\n")
            metadata = {
                "schema_version": 1, "records": count, "sha256": manifest["sha256"],
                "updated_at": manifest.get("completed_at"), "source": manifest.get("source"),
                "license": manifest.get("license", "CC-BY-4.0"), "attribution": "bio.tools contributors",
                "definition_digest": digest.hexdigest(), "execution_status": "definition_only",
                "scope": "All records in the verified snapshot; no execution or scientific validation inferred.",
            }
            db.execute("INSERT INTO catalog_metadata VALUES (?)", (_canonical(metadata).decode(),))
            db.commit()
        if destination.suffix == ".gz":
            # Deterministic compressed distribution; readers expand it once for indexed reads.
            packed = staging.with_suffix(".gz")
            try:
                with staging.open("rb") as source, packed.open("wb") as target:
                    with gzip.GzipFile(fileobj=target, mode="wb", filename="", mtime=0) as compressor:
                        while chunk := source.read(1024 * 1024):
                            compressor.write(chunk)
                os.replace(packed, destination)
            finally:
                packed.unlink(missing_ok=True)
        else:
            os.replace(staging, destination)
        return metadata
    finally:
        staging.unlink(missing_ok=True)


_MAX_EXPANDED_BYTES = 512 * 1024 * 1024
_SQLITE_MAGIC = b"SQLite format 3\x00"

# Guards the expansion and the one connection kept open on it, and serialises
# the queries that share that connection.
_EXPANSION_LOCK = threading.RLock()
_EXPANSION_CONNECTION: tuple[Path, sqlite3.Connection] | None = None
_PRIVATE_EXPANSION_DIR: tempfile.TemporaryDirectory[str] | None = None
# Expansions a query in this process found damaged: path -> (size,
# modification time) the file had then. One that still looks like that is not
# used again; each path is rebuilt once per process.
_DAMAGED_EXPANSIONS: dict[Path, tuple[int, int]] = {}


class _DamagedExpansion(Exception):
    """A query failed on an expansion that has now been discarded."""


def _is_private_directory(directory: Path) -> bool:
    """Whether only the current user can put files into ``directory``."""
    try:
        info = directory.lstat()
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        return False
    if sys.platform == "win32":
        # st_mode says nothing about who may write on Windows, and on a data
        # drive every signed-in user may create files by default.
        return _inside_user_profile(directory)
    return info.st_uid == os.getuid() and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)


def _inside_user_profile(directory: Path) -> bool:
    """Whether ``directory`` lies in this user's profile or local app data.

    Other accounts cannot create files there. That holds for the per-user
    temp directory too, which is inside the profile unless TEMP was pointed
    elsewhere; a temp directory elsewhere is not trusted.
    """
    try:
        resolved = directory.resolve(strict=True)
    except OSError:
        return False
    for variable in ("USERPROFILE", "LOCALAPPDATA"):
        value = os.environ.get(variable, "")
        if not value or not os.path.isabs(value):
            continue
        try:
            root = Path(value).resolve(strict=True)
        except OSError:
            continue
        if resolved.is_relative_to(root):
            return True
    return False


def _private_expansion_dir() -> Path:
    global _PRIVATE_EXPANSION_DIR
    if _PRIVATE_EXPANSION_DIR is None:
        _PRIVATE_EXPANSION_DIR = tempfile.TemporaryDirectory(
            prefix="bionodulo-registry-", ignore_cleanup_errors=True
        )
    return Path(_PRIVATE_EXPANSION_DIR.name)


def _expansion_dir() -> Path:
    """Where expanded catalogs are kept between processes.

    ``BIONODULO_CACHE_DIR`` (an absolute path) names the cache root, else the
    system temp directory. The system temp directory may be shared with other
    users, who could plant a database there under the expected name. A
    directory this user does not own alone is therefore not used: the
    expansion then goes to a private directory that lives as long as the
    process, at the cost of expanding again next time.
    """
    configured = os.environ.get("BIONODULO_CACHE_DIR", "").strip()
    root = Path(configured) if configured and Path(configured).is_absolute() else Path(tempfile.gettempdir())
    shared = root / "bionodulo-biotools"
    try:
        shared.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        pass
    if _is_private_directory(shared):
        return shared
    return _private_expansion_dir()


def _holds_whole_database(path: Path) -> bool:
    """Whether ``path`` is as long as its SQLite header says the database is.

    A machine that stops shortly after an expansion was renamed into place,
    or a cleaner that truncates temporary files, leaves a shorter file whose
    header still names the full size.
    """
    try:
        with path.open("rb") as handle:
            header = handle.read(100)
            size = os.fstat(handle.fileno()).st_size
    except OSError:
        return False
    if len(header) < 100 or not header.startswith(_SQLITE_MAGIC):
        return False
    page_size = int.from_bytes(header[16:18], "big")
    page_size = 65536 if page_size == 1 else page_size
    pages = int.from_bytes(header[28:32], "big")
    if pages == 0 or header[24:28] != header[92:96]:
        # A writer that does not keep the page count in the header.
        return page_size > 0 and size > 0 and size % page_size == 0
    return size == page_size * pages


def _usable_expansion(path: Path) -> bool:
    try:
        info = path.stat()
    except OSError:
        return False
    if _DAMAGED_EXPANSIONS.get(path) == (info.st_size, info.st_mtime_ns):
        return False
    return _holds_whole_database(path)


def _write_expansion(packed: str, target: Path) -> None:
    """Expand ``packed`` and rename it to ``target``, unless another copy is in the way."""
    handle, name = tempfile.mkstemp(prefix=f".{target.stem[:16]}-", suffix=".partial", dir=target.parent)
    staging = Path(name)
    try:
        total = 0
        with os.fdopen(handle, "wb") as output, gzip.open(packed, "rb") as source:
            while chunk := source.read(1024 * 1024):
                total += len(chunk)
                if total > _MAX_EXPANDED_BYTES:
                    raise RegistryCatalogError("Expanded catalog exceeds 512 MiB")
                output.write(chunk)
            # On disk before the name is, so a crash cannot leave a short
            # file under the name other processes trust.
            output.flush()
            os.fsync(output.fileno())
        try:
            os.replace(staging, target)
        except OSError:
            # Another process finished the same expansion first, or holds a
            # damaged copy open (Windows refuses to replace an open file).
            # The caller looks at what is there.
            pass
    finally:
        staging.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def _expand_catalog(path: str, size: int, modified: int) -> Path:
    """Expand a packed catalog once per content and return the SQLite file.

    The file is named after the SHA-256 of the packed catalog, so every
    process on the host that ships the same catalog shares one expanded copy
    instead of writing its own. It is written under a temporary name and
    renamed into place, so a reader never sees a partial file. A copy that
    is shorter than its header says, or that a query found damaged, is
    written again; when it cannot be replaced, this process expands its own.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as packed:
        while chunk := packed.read(1024 * 1024):
            digest.update(chunk)
    target = _expansion_dir() / f"{digest.hexdigest()}.sqlite"
    if _usable_expansion(target):
        return target
    _write_expansion(path, target)
    if _usable_expansion(target):
        return target
    private = _private_expansion_dir() / target.name
    if private != target:
        _write_expansion(path, private)
        if _usable_expansion(private):
            return private
    raise RegistryCatalogError("The packed catalog does not expand to a whole SQLite database")


def _discard_damaged_expansion(db: sqlite3.Connection) -> bool:
    """Drop the kept connection ``db`` and its file after a query failed on it.

    Hold ``_EXPANSION_LOCK``. Returns whether the query may be tried again on
    a fresh expansion, which is once per path and process.
    """
    global _EXPANSION_CONNECTION
    if _EXPANSION_CONNECTION is None or _EXPANSION_CONNECTION[1] is not db:
        return False
    expanded = _EXPANSION_CONNECTION[0]
    if expanded in _DAMAGED_EXPANSIONS:
        return False
    db.close()
    _EXPANSION_CONNECTION = None
    try:
        info = expanded.stat()
        _DAMAGED_EXPANSIONS[expanded] = (info.st_size, info.st_mtime_ns)
        expanded.unlink()
    except OSError:
        # Gone already, or held open by another process; either way it is
        # not used again.
        _DAMAGED_EXPANSIONS.setdefault(expanded, (-1, -1))
    _expand_catalog.cache_clear()
    return True


def _open_read_only(path: Path, *, shared: bool = False) -> sqlite3.Connection:
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, check_same_thread=not shared)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
    except sqlite3.Error:
        db.close()
        raise
    return db


def _expansion_connection(packed: Path) -> sqlite3.Connection:
    """The connection kept open on the expansion of ``packed``; hold ``_EXPANSION_LOCK``."""
    global _EXPANSION_CONNECTION
    info = packed.stat()
    key = (str(packed), info.st_size, info.st_mtime_ns)
    expanded = _expand_catalog(*key)
    if _EXPANSION_CONNECTION is not None and _EXPANSION_CONNECTION[0] == expanded:
        return _EXPANSION_CONNECTION[1]
    if _EXPANSION_CONNECTION is not None:
        _EXPANSION_CONNECTION[1].close()
        _EXPANSION_CONNECTION = None
    if not expanded.is_file():
        # The expanded copy was cleared away (a temp cleaner) after this
        # process last used it.
        _expand_catalog.cache_clear()
        expanded = _expand_catalog(*key)
    # Queries arrive from the event loop and from worker threads; the lock
    # lets them share the one connection.
    db = _open_read_only(expanded, shared=True)
    _EXPANSION_CONNECTION = (expanded, db)
    return db


class RegistryCatalog:
    """Read-only, bounded queries against a generated catalog."""

    def __init__(self, path: Path | None = None):
        self.path = path or Path(os.environ.get("BIONODULO_REGISTRY_CATALOG", str(DEFAULT_CATALOG)))

    @contextmanager
    def _database(self, *, may_rebuild: bool = True) -> Iterator[sqlite3.Connection]:
        """Yield a read-only connection for one query.

        A packed (``.gz``) catalog, which is what ships, is expanded once and
        queried through one connection that stays open. A plain SQLite file is
        opened per query and closed again, so whoever generated it can replace
        it while the app runs (an open file cannot be replaced on Windows).
        With ``may_rebuild``, a database error from an expansion discards it
        and raises ``_DamagedExpansion``, so the query can be tried again.
        """
        with _EXPANSION_LOCK:
            try:
                path = self.path.resolve()
                packed = path.suffix == ".gz"
                db = _expansion_connection(path) if packed else _open_read_only(path)
            except (sqlite3.Error, OSError, EOFError) as error:
                raise RegistryCatalogError("Generated bio.tools catalog is unavailable") from error
            try:
                yield db
            except sqlite3.DatabaseError as error:
                if packed and may_rebuild and _discard_damaged_expansion(db):
                    raise _DamagedExpansion from error
                raise
            finally:
                if not packed:
                    db.close()

    def _read(self, query: Callable[[sqlite3.Connection], _T]) -> _T:
        """Run ``query`` on the catalog, once more on a new expansion if it found the old one damaged."""
        try:
            with self._database() as db:
                return query(db)
        except _DamagedExpansion:
            pass
        with self._database(may_rebuild=False) as db:
            return query(db)

    @staticmethod
    def _metadata(db: sqlite3.Connection) -> dict[str, Any]:
        rows = db.execute("SELECT value FROM catalog_metadata").fetchall()
        if len(rows) != 1:
            raise RegistryCatalogError("Catalog requires exactly one metadata record")
        metadata = json.loads(rows[0][0])
        if metadata.get("schema_version") != 1 or type(metadata.get("records")) is not int:
            raise RegistryCatalogError("Unsupported generated catalog metadata")
        return metadata

    @staticmethod
    def _decode(blob: bytes) -> dict[str, Any]:
        # Source records are bounded by the snapshot verifier; enforce on read as well.
        inflater = zlib.decompressobj()
        payload = inflater.decompress(blob, 32 * 1024 * 1024 + 1)
        if len(payload) > 32 * 1024 * 1024 or not inflater.eof or inflater.unused_data:
            raise RegistryCatalogError("Invalid or oversized catalog definition")
        value = json.loads(payload)
        if not isinstance(value, dict) or value.get("node_id") != generated_node_id(value.get("accession", "")):
            raise RegistryCatalogError("Catalog node identity mismatch")
        if value.get("execution_status") != "definition_only" or value.get("blockers") != [EXECUTION_BLOCKER]:
            raise RegistryCatalogError("Registry metadata cannot authorize execution")
        if hashlib.sha256(_canonical(value.get("source_record"))).hexdigest() != value.get("source_record_sha256"):
            raise RegistryCatalogError("Catalog source record digest mismatch")
        return value

    def get(self, node_id: str) -> dict[str, Any] | None:
        if NODE_ID_PATTERN.fullmatch(node_id) is None:
            return None

        def query(db: sqlite3.Connection) -> dict[str, Any] | None:
            row = db.execute("SELECT definition FROM definitions WHERE node_id = ?", (node_id,)).fetchone()
            if row is None:
                return None
            value = self._decode(row[0])
            if value["node_id"] != node_id:
                raise RegistryCatalogError("Catalog lookup identity mismatch")
            return value

        return self._read(query)

    def verify(self) -> dict[str, Any]:
        """Exhaustively verify every generated record, projection and denominator."""
        return self._read(self._verify)

    def _verify(self, db: sqlite3.Connection) -> dict[str, Any]:
        metadata = self._metadata(db)
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RegistryCatalogError("Catalog SQLite integrity check failed")
        count = 0
        digest = hashlib.sha256()
        for node_id, accession, blob in db.execute(
            "SELECT node_id, accession, definition FROM definitions ORDER BY node_id"
        ):
            value = self._decode(blob)
            if value["node_id"] != node_id or value["accession"].casefold() != accession:
                raise RegistryCatalogError("Catalog row identity mismatch")
            expected = generate_definition(value["source_record"], metadata["sha256"])
            if expected != value:
                raise RegistryCatalogError("Catalog definition differs from source-derived projection")
            digest.update(_canonical(value) + b"\n")
            count += 1
        if count != metadata["records"] or digest.hexdigest() != metadata["definition_digest"]:
            raise RegistryCatalogError("Catalog count or definition digest mismatch")
        return {**metadata, "verified_definitions": count, "executable_definitions": 0}

    def search(self, query: str = "", *, offset: int = 0, limit: int = 40) -> dict[str, Any]:
        if not 1 <= limit <= 100 or offset < 0 or len(query) > 256:
            raise RegistryCatalogError("Invalid catalog query bounds")
        normalized = query.strip().casefold()
        literal = normalized.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = "%" + literal + "%"

        def run(db: sqlite3.Connection) -> dict[str, Any]:
            metadata = self._metadata(db)
            if not normalized:
                matched = metadata["records"]
                rows = db.execute("SELECT definition FROM definitions ORDER BY name, node_id LIMIT ? OFFSET ?",
                                  (limit, offset))
            else:
                matched = db.execute("SELECT count(*) FROM definitions WHERE search_text LIKE ? ESCAPE '\\'",
                                     (pattern,)).fetchone()[0]
                rows = db.execute("""SELECT definition FROM definitions WHERE search_text LIKE ? ESCAPE '\\'
                    ORDER BY CASE WHEN accession = ? THEN 0 WHEN name = ? THEN 1 ELSE 2 END, name, node_id
                    LIMIT ? OFFSET ?""", (pattern, normalized, normalized, limit, offset))
            entries = []
            for (blob,) in rows:
                definition = self._decode(blob)
                entries.append({key: definition[key] for key in (
                    "node_id", "accession", "name", "description", "tool_types", "topics", "operations",
                    "execution_status", "blockers", "reference_url",
                )} | {"linked_node_ids": [], "runnable_node_ids": []})
            return {"schema_version": 1, "total": metadata["records"], "matched_count": matched,
                    "offset": offset, "limit": limit, "snapshot": metadata, "entries": entries}

        return self._read(run)


class RegistryDefinitionNode(BaseNode):
    """One shared non-executable adapter for all generated registry definitions."""

    CATEGORY = "bio.tools / Generated definitions"
    REQUIRES_EXTERNAL_TOOLS = False
    OUTPUT_NODE = True  # A definition cannot be silently pruned as an unused intermediate.
    EXPERIMENTAL = True
    REGISTRY_ORIGIN: ClassVar[dict[str, Any]] = {}

    async def run(self, **kwargs: Any) -> tuple[Any, ...]:
        raise RegistryExecutionUnavailable(f"{self.NODE_ID}: {EXECUTION_BLOCKER}")


def bind_registry_definition(definition: dict[str, Any]) -> type[BaseNode]:
    origin = {key: value for key, value in definition.items() if key != "source_record"}
    return type("GeneratedRegistryDefinition", (RegistryDefinitionNode,), {
        "__module__": __name__, "NODE_ID": definition["node_id"],
        "DISPLAY_NAME": definition["name"], "DESCRIPTION": definition["description"],
        "SEARCH_ALIASES": [definition["accession"], *definition["operations"]],
        "DOCUMENTATION_URL": definition["reference_url"], "REGISTRY_ORIGIN": origin,
        "CITATION_TEXT": "bio.tools contributors, CC-BY-4.0. " + definition["reference_url"],
    })


def registry_definition_types(workflow: dict[str, Any]) -> list[str]:
    """The registry-definition node types a workflow uses at any level, sorted: they cannot execute."""
    found: set[str] = set()
    pending = [workflow]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        nodes = current.get("nodes", [])
        if isinstance(nodes, dict):
            nodes = list(nodes.values())
        if not isinstance(nodes, (list, tuple)):
            continue
        for node in nodes:
            node_type = node.get("type", "") if isinstance(node, dict) else getattr(node, "type", "")
            if isinstance(node_type, str) and NODE_ID_PATTERN.fullmatch(node_type):
                found.add(node_type)
            if isinstance(node, dict) and node_type == "subgraph":
                params = node.get("params", {})
                inner = params.get("workflow") if isinstance(params, dict) else None
                if isinstance(inner, dict):
                    pending.append(inner)
    return sorted(found)


def registry_execution_blockers(workflow: dict[str, Any], registry: Any = None) -> list[str]:
    """Definitions cannot execute, even with forged client flags or missing catalog.

    Executable adapters use their own contract-derived IDs. No custom class may
    turn the reserved registry-definition namespace into an execution admission.
    """
    return [f"{node_type}: {EXECUTION_BLOCKER}" for node_type in registry_definition_types(workflow)]
