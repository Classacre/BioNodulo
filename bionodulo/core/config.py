"""Settings dataclass with YAML/JSON config loading for BioNodulo.

Supports environment variable overrides with BIONODULO_ prefix,
per-user JSON settings, and directory management.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, get_args, get_origin, get_type_hints

import yaml

from bionodulo.core.workspace import resolve_workspace_root

if TYPE_CHECKING:
    from bionodulo.execution.queue import RunQueue

logger = logging.getLogger(__name__)

_CONFIG_FILE_NAMES = ("bionodulo.yaml", "bionodulo.yml", "bionodulo.json")


@dataclass
class ExecutionSettings:
    """Execution-specific configuration."""

    # Nodes of one run that execute at the same time.
    max_workers: int = 4
    # Runs that execute at the same time.
    max_concurrent_runs: int = 1
    env_isolation: str = "auto"
    timeout_seconds: int = 3600
    # How node input files are fingerprinted for the result cache:
    # "fast" (sha256 of a file up to 64 MiB, for the files of one step up to
    # 1 GiB together; of a larger one, and of the files inside a folder, the
    # size and samples of 1 MiB from the first, middle and last part; never
    # the modification time), "strong" (sha256 of contents), or "off"
    # (path-only).
    content_hashing: str = "fast"
    # Recovery behaviour for runs interrupted by a restart:
    # "manual" (default) keeps today's behaviour — orphans are marked
    # interrupted and surface in history for the user to retry.
    # "auto_resume" (BIONODULO_EXECUTION__ON_INTERRUPT=auto_resume) resubmits
    # checkpointed orphans and re-enqueues never-started pending runs.
    on_interrupt: Literal["manual", "auto_resume"] = "manual"

    def __post_init__(self) -> None:
        if self.on_interrupt not in ("manual", "auto_resume"):
            self.on_interrupt = "manual"


_TRUE_FLAGS = ("1", "true", "yes", "on")


def env_flag(name: str) -> bool:
    """Whether the environment variable *name* is set to 1, true, yes or on."""
    return os.environ.get(name, "").strip().lower() in _TRUE_FLAGS


def editor_mode_from_env() -> bool:
    """Whether this process is the shared editor backend (``BIONODULO_EDITOR_MODE``)."""
    return env_flag("BIONODULO_EDITOR_MODE")


# The website that holds the cloud accounts, and the token address of the
# sign-in those accounts use.
DEFAULT_ACCOUNT_URL = "https://bionodulo.com"
DEFAULT_OAUTH_TOKEN_URL = "https://clerk.bionodulo.com/oauth/token"

_WEBSITE_ADDRESS = re.compile(
    r"(https?)://([a-z0-9-]+(?:\.[a-z0-9-]+)*|\[::1\])(?::([0-9]{1,5}))?/?", re.IGNORECASE | re.ASCII
)
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})


def website_address(text: str) -> str | None:
    """The origin *text* names when it can be a website for cloud accounts, else None.

    A person's sign-in is sent there, so the address is https (http only on
    this computer, for tests) and nothing but scheme, host and port: no user,
    path, query or fragment. The whole text has to have that form. It is not
    given to ``urlsplit``, which drops a line break inside the text and accepts
    blanks in a host.
    """
    match = _WEBSITE_ADDRESS.fullmatch(text.strip())
    if match is None:
        return None
    scheme, host = match[1].lower(), match[2].lower()
    if scheme == "http" and host not in _LOOPBACK_HOSTS:
        return None
    default_port = 443 if scheme == "https" else 80
    port = int(match[3] or default_port)
    if not 0 < port < 65536:
        return None
    return f"{scheme}://{host}" if port == default_port else f"{scheme}://{host}:{port}"


@dataclass
class CloudSettings:
    """Deployment mode and public sign-in configuration, read from BIONODULO_* env.

    Everything except ``proxy_secret`` is non-secret and reaches the frontend
    through ``/api/config``.
    """

    # Shared-editor mode: the app runs as a STATELESS, multi-tenant editing
    # backend (builtins-only registry; no run queue / executor / HPC / collab).
    # Requests must carry `proxy_secret`, injected by the website's proxy.
    editor_mode: bool = False
    proxy_secret: str = ""
    clerk_publishable_key: str = ""
    # Clerk OAuth application (public client) for the desktop Authorization Code
    # + PKCE sign-in. client_id is non-secret; authorize/token URLs are the Clerk
    # OAuth provider endpoints for this instance.
    oauth_client_id: str = ""
    oauth_authorize_url: str = ""
    oauth_token_url: str = ""
    # The website a signed-in person's plan, credits and files are read from;
    # empty when there is none.
    account_url: str = ""
    # The operator named the website (BIONODULO_ACCOUNT_URL).
    account_url_given: bool = False

    @classmethod
    def from_env(cls) -> CloudSettings:
        """The settings the BIONODULO_* variables give.

        ``BIONODULO_ACCOUNT_URL`` names the website. Without it that is
        bionodulo.com, but only for the sign-in that belongs to it: an account
        of another provider is not shown there. The shared editor is served by
        the website itself and reads none.
        """
        editor_mode = editor_mode_from_env()
        clerk_publishable_key = os.environ.get("BIONODULO_CLERK_PUBLISHABLE_KEY", "").strip()
        oauth_token_url = os.environ.get("BIONODULO_OAUTH_TOKEN_URL", "").strip() or DEFAULT_OAUTH_TOKEN_URL
        named = "" if editor_mode else os.environ.get("BIONODULO_ACCOUNT_URL", "").strip()
        account_url = website_address(named) or ""
        if named and not account_url:
            # The value stays out of the log: it can hold a password.
            logger.error(
                "BIONODULO_ACCOUNT_URL is not used: it has to be an https address without a path, such as "
                "https://bionodulo.com, or http://localhost:<port> for a test. Cloud accounts are off."
            )
        elif (
            not named and not editor_mode and not clerk_publishable_key
            and oauth_token_url == DEFAULT_OAUTH_TOKEN_URL
        ):
            account_url = DEFAULT_ACCOUNT_URL
        return cls(
            editor_mode=editor_mode,
            proxy_secret=os.environ.get("BIONODULO_PROXY_SECRET", "").strip(),
            clerk_publishable_key=clerk_publishable_key,
            # OAuth 2.0 + PKCE for the desktop app. client_id and the Clerk
            # endpoint URLs are non-secret public values -- they belong in the
            # distributed binary -- so fall back to the BioNodulo Clerk app
            # when the env vars are absent. Deployments can override them.
            oauth_client_id=os.environ.get("BIONODULO_OAUTH_CLIENT_ID", "").strip()
            or "FCecssIqa03P8Yar",
            oauth_authorize_url=os.environ.get("BIONODULO_OAUTH_AUTHORIZE_URL", "").strip()
            or "https://clerk.bionodulo.com/oauth/authorize",
            oauth_token_url=oauth_token_url,
            account_url=account_url,
            account_url_given=bool(named and account_url),
        )

    def public_config(self, *, on_this_computer: bool = False) -> dict[str, Any]:
        """Frontend boot config. Everything except the proxy secret.

        ``user`` and ``team`` belong to the website-hosted editor, which fills
        them itself; this backend never has them. ``accountUrl`` is the website
        a local app's page asks for a signed-in person's account; the hosted
        editor is on that website already and gets none. A page that was not
        opened *on_this_computer* gets only an address the operator named:
        bionodulo.com answers pages on localhost and 127.0.0.1 alone, and its
        sign-in returns to 127.0.0.1 of the person's own computer.
        """
        told = not self.editor_mode and (on_this_computer or self.account_url_given)
        return {
            "editorMode": self.editor_mode,
            "user": None,
            "team": None,
            "accountUrl": (self.account_url or None) if told else None,
            "clerkPublishableKey": self.clerk_publishable_key or None,
            "oauth": (
                {
                    "clientId": self.oauth_client_id,
                    "authorizeUrl": self.oauth_authorize_url,
                    "tokenUrl": self.oauth_token_url,
                }
                if self.oauth_client_id and self.oauth_authorize_url and self.oauth_token_url
                else None
            ),
        }


@dataclass
class Settings:
    """BioNodulo core settings loaded from config file and environment."""

    project_root: Path = field(default_factory=resolve_workspace_root)
    cache_dir: Path = field(default_factory=lambda: Path("cache"))
    custom_nodes_dir: Path = field(default_factory=lambda: Path("custom_nodes"))
    api_secrets: dict[str, str] = field(default_factory=dict)
    execution: ExecutionSettings = field(default_factory=ExecutionSettings)
    settings_file: Path = field(default_factory=lambda: Path("bionodulo.settings.json"))

    def __post_init__(self) -> None:
        self.project_root = Path(self.project_root)
        self.cache_dir = Path(self.cache_dir)
        self.custom_nodes_dir = Path(self.custom_nodes_dir)
        self.settings_file = Path(self.settings_file)

        if not self.cache_dir.is_absolute():
            self.cache_dir = self.project_root / self.cache_dir
        if not self.custom_nodes_dir.is_absolute():
            self.custom_nodes_dir = self.project_root / self.custom_nodes_dir
        if not self.settings_file.is_absolute():
            self.settings_file = self.project_root / self.settings_file

    @property
    def runs_dir(self) -> Path:
        """Where runs are stored. The run store and the executor always use this place."""
        return self.project_root / "runs"

    @classmethod
    def from_env(cls, workspace_root: Path | None = None) -> Settings:
        """Settings from the workspace config file, overridden by environment variables.

        The config file is ``$BIONODULO_CONFIG``, else the first of
        bionodulo.yaml, bionodulo.yml and bionodulo.json in the workspace root
        (*workspace_root*, by default :func:`resolve_workspace_root`).
        ``BIONODULO_<FIELD>`` and ``BIONODULO_<FIELD>__<KEY>`` variables
        override it key by key, for example
        ``BIONODULO_EXECUTION__MAX_WORKERS=8``; a section can also be given
        whole as a JSON object, ``BIONODULO_EXECUTION='{"max_workers": 8}'``.
        Values are converted to the type of the field they set; unknown keys
        and values that do not fit are logged and ignored.

        A section (``execution``, ``api_secrets``) is built in three layers,
        whatever order the environment lists the variables in: the config
        file's section, then the whole-section variable merged into it key by
        key, then the keyed variables.
        """
        project_root = Path(workspace_root or resolve_workspace_root()).resolve()

        config_data: Any = {}
        config_path = _config_path(project_root)
        if config_path is not None:
            config_data = load_config(config_path)
        if not isinstance(config_data, dict):
            logger.warning("Ignoring %s: the config file must hold a mapping of settings", config_path)
            config_data = {}

        overrides = _collect_env_overrides()
        in_file, in_environment = config_data.get("api_secrets"), overrides.get("api_secrets")
        if isinstance(in_file, dict) and isinstance(in_environment, dict):
            overrides["api_secrets"] = named_as_in(in_file, in_environment)
        merged = _deep_merge(config_data, overrides)
        values = _typed_fields(cls, merged, "")
        values["project_root"] = Path(values.get("project_root", project_root)).resolve()
        return cls(**values)

    def ensure_directories(self) -> None:
        self.project_root.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.custom_nodes_dir.mkdir(parents=True, exist_ok=True)

    def effective_dump(self) -> dict[str, Any]:
        """Resolved settings as a JSON-safe dict with secrets masked.

        Every ``api_secrets`` value is masked, and so is any value under a key
        that looks secret (token/secret/password/key/credential). Used by
        ``bionodulo --dump-config``.
        """
        from bionodulo.core.credentials import REDACTED, redact_tree

        result = _jsonable(asdict(self))
        result["runs_dir"] = str(self.runs_dir)
        # The names stay, so the dump shows which secrets are configured; the
        # tree mask would take the whole section for a secret's value.
        secret_names = result.pop("api_secrets")
        masked = redact_tree(result)
        masked["api_secrets"] = {key: REDACTED for key in secret_names}
        return masked


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_jsonable(i) for i in obj]
    return obj


def _config_path(project_root: Path) -> Path | None:
    configured = os.environ.get("BIONODULO_CONFIG")
    if configured:
        path = Path(configured)
        return path if path.exists() else None
    for name in _CONFIG_FILE_NAMES:
        candidate = project_root / name
        if candidate.exists():
            return candidate
    return None


def load_config(path: Path) -> Any:
    if not path.exists():
        return {}
    content = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix in (".yaml", ".yml"):
        return yaml.safe_load(content) or {}
    if suffix == ".json":
        return json.loads(content) or {}
    try:
        return yaml.safe_load(content) or {}
    except yaml.YAMLError:
        return json.loads(content) or {}


def _collect_env_overrides() -> dict[str, Any]:
    """Values of the BIONODULO_* variables that name a Settings field, as text.

    A variable naming a whole section, such as ``BIONODULO_EXECUTION`` or
    ``BIONODULO_API_SECRETS``, holds that section as a JSON object, decoded
    here so it merges with the config file key by key like any other
    override. Keyed variables such as ``BIONODULO_EXECUTION__MAX_WORKERS``
    override inside it, whatever order the environment lists them in.

    Other BIONODULO_* variables (ROOT, HOST, EDITOR_MODE, PROXY_SECRET, ...)
    configure the process, not these settings, and are left out.
    """
    hints = get_type_hints(Settings)
    known = {f.name for f in fields(Settings) if f.init}
    variables: list[tuple[list[str], str]] = []
    prefix = "BIONODULO_"
    for key, value in os.environ.items():
        if not key.startswith(prefix):
            continue
        parts = key[len(prefix):].lower().split("__")
        if parts[0] not in known or not all(parts):
            continue
        variables.append((parts, value))

    overrides: dict[str, Any] = {}
    for parts, text in sorted(variables, key=lambda variable: len(variable[0])):
        setting: Any = text
        if len(parts) == 1 and _holds_mapping(hints[parts[0]]):
            setting = _json_section(text)
            if setting is None:
                logger.warning("Ignoring setting %r: expected a JSON object of settings", parts[0])
                continue
        target = overrides
        for part in parts[:-1]:
            child = target.get(part)
            if not isinstance(child, dict):
                child = target[part] = {}
            target = child
        target[parts[-1]] = setting
    return overrides


def _is_section(hint: Any) -> bool:
    return isinstance(hint, type) and is_dataclass(hint)


def _holds_mapping(hint: Any) -> bool:
    """Whether a field is set as a whole JSON object (a section or a dict of values)."""
    return _is_section(hint) or get_origin(hint) is dict


def _json_section(value: str) -> dict[str, Any] | None:
    """The JSON object in *value*, or None when it holds anything else."""
    try:
        decoded = json.loads(value)
    except ValueError:
        return None
    return decoded if isinstance(decoded, dict) else None


def named_as_in(names: Iterable[Any], secrets: Mapping[str, Any]) -> dict[str, Any]:
    """*secrets* under the spelling in *names*, so that one replaces the secret of the same name there.

    The case of a name says nothing: a variable of the environment names its
    secret in lower case, whatever the person wrote.
    """
    spelling = {str(name).casefold(): name for name in names}
    return {spelling.get(str(name).casefold(), name): value for name, value in secrets.items()}


def _deep_merge(base: Mapping[str, Any], overrides: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overrides.items():
        current = merged.get(key)
        if isinstance(current, Mapping) and isinstance(value, Mapping):
            merged[key] = _deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def _typed_fields(cls: type, data: Mapping[str, Any], prefix: str) -> dict[str, Any]:
    """Constructor arguments for dataclass *cls*, each converted to its field type."""
    hints = get_type_hints(cls)
    known = {f.name for f in fields(cls) if f.init}
    values: dict[str, Any] = {}
    for key, value in data.items():
        name = f"{prefix}{key}"
        if key not in known:
            logger.warning("Ignoring unknown setting %r", name)
            continue
        if value is None:
            continue
        hint = hints[key]
        try:
            if _is_section(hint):
                if not isinstance(value, Mapping):
                    raise ValueError("expected a mapping of settings")
                values[key] = hint(**_typed_fields(hint, value, f"{name}."))
            else:
                values[key] = _coerce(value, hint)
        except ValueError as exc:
            logger.warning("Ignoring setting %r: %s", name, exc)
    return values


def _coerce(value: Any, hint: Any) -> Any:
    """Convert a config-file or environment value to *hint*.

    Errors never quote the value, which may be a secret.
    """
    if hint is int:
        if isinstance(value, bool):
            raise ValueError("expected a whole number")
        if isinstance(value, int):
            return value
        try:
            return int(str(value).strip())
        except ValueError:
            raise ValueError("expected a whole number") from None
    if hint is Path:
        if not isinstance(value, (str, Path)):
            raise ValueError("expected a path")
        return Path(value)
    if hint is str or get_origin(hint) is Literal:
        if isinstance(value, bool):
            raise ValueError("expected text; quote on/off/yes/no, which YAML reads as true or false")
        if isinstance(value, (Mapping, list)):
            raise ValueError("expected a single value")
        return str(value)
    if get_origin(hint) is dict and get_args(hint) == (str, str):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise ValueError("expected a mapping or a JSON object") from None
        if not isinstance(value, Mapping):
            raise ValueError("expected a mapping")
        return {str(k): str(v) for k, v in value.items() if v is not None}
    raise ValueError(f"unsupported setting type {hint!r}")


class SettingsManager:
    """Per-user JSON settings file manager.

    The editor keeps its own defaults for interface settings. The defaults
    here are only the settings the backend itself reads.
    """

    def __init__(self, settings_file: Path, *, persistent: bool = True) -> None:
        self._settings_file = settings_file
        self._persistent = persistent
        self._defaults: dict[str, Any] = {
            "bionodulo.llm.provider": "openai",
            "bionodulo.llm.model": "gpt-4.1-mini",
            "bionodulo.llm.baseUrl": "",
            "bionodulo.llm.apiKey": "",
            "bionodulo.llm.temperature": 0.2,
            "bionodulo.llm.maxTokens": 4096,
            # Lets the assistant write custom-node code, import skill folders,
            # run the Feynman CLI, download from any public address and start
            # runs without asking.
            "bionodulo.ai.allowCodeTools": False,
            "bionodulo.collab.enabled": False,
        }
        self._settings: dict[str, Any] = {}
        self._unreadable = False
        if persistent:
            self._load()

    def _load(self) -> None:
        if not self._settings_file.exists():
            return
        try:
            loaded = json.loads(self._settings_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._unreadable = True
            return
        if isinstance(loaded, dict):
            self._settings = self._flatten_app_settings(loaded)
        else:
            self._unreadable = True

    @staticmethod
    def _flatten_app_settings(settings: dict[str, Any]) -> dict[str, Any]:
        """Keep application setting IDs literal, including legacy nested values.

        The frontend and bulk API use dotted IDs such as ``bionodulo.theme``.
        Older single-setting writes stored those IDs as nested dictionaries,
        which left bulk reads and runtime consumers looking at stale values.
        """
        result = dict(settings)
        nested = result.get("bionodulo")
        if isinstance(nested, dict):
            result.pop("bionodulo")

            def visit(prefix: str, values: dict[str, Any]) -> None:
                for key, value in values.items():
                    setting_id = f"{prefix}.{key}"
                    if isinstance(value, dict):
                        visit(setting_id, value)
                    else:
                        result[setting_id] = value

            visit("bionodulo", nested)
        return result

    def _save(self) -> None:
        if not self._persistent:
            return
        # The file holds provider API keys. Writing it in place and crashing
        # half way would leave invalid JSON, which _load treats as "no
        # settings": write a sibling file and swap it in.
        directory = self._settings_file.parent
        directory.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._settings, indent=2, sort_keys=True, ensure_ascii=False)
        fd, temp_name = tempfile.mkstemp(dir=directory, prefix=f".{self._settings_file.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(temp_name, self._settings_file)
        except BaseException:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            raise

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._settings:
            return self._settings[key]
        return self._defaults.get(key, default)

    def is_set(self, key: str) -> bool:
        """Whether the user has saved a value for *key* (a default does not count)."""
        return key in self._settings

    def get_all(self) -> dict[str, Any]:
        merged = dict(self._defaults)
        merged.update(self._settings)
        return merged

    def set(self, key: str, value: Any) -> None:
        self._settings[key] = value
        self._save()

    def set_many(self, settings: dict[str, Any]) -> None:
        self._settings.update(self._flatten_app_settings(settings))
        self._save()

    def reset(self, key: str) -> None:
        if key in self._settings:
            del self._settings[key]
        self._save()

    @property
    def settings_file(self) -> Path:
        return self._settings_file

    @property
    def file_unreadable(self) -> bool:
        """Whether a settings file exists that could not be read as settings.

        Its values are not in use; the next save replaces the file.
        """
        return self._unreadable


MAX_WORKERS_KEY = "bionodulo.execution.maxWorkers"
MAX_CONCURRENT_RUNS_KEY = "bionodulo.execution.maxConcurrentRuns"
# Saved at the first start that made the carry-over below, carried or not.
RUN_CONCURRENCY_CARRIED_KEY = "bionodulo.execution.maxConcurrentRunsCarriedOver"
RUN_RETENTION_KEY = "bionodulo.execution.runRetention"
QUEUE_HISTORY_SIZE_KEY = "bionodulo.queueHistorySize"
DEFAULT_QUEUE_HISTORY_SIZE = 100


def _whole_number(value: Any, minimum: int) -> int | None:
    """*value* as an int raised to at least *minimum*, or None when it is no number."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return None


def carry_over_run_concurrency(settings_manager: SettingsManager) -> None:
    """Keep the run concurrency of someone who changed maxWorkers before it was split.

    ``bionodulo.execution.maxWorkers`` used to limit both the runs executing at
    once and the nodes of one run. It now limits only the nodes, and
    ``bionodulo.execution.maxConcurrentRuns`` (default 1) the runs. At the
    first start of a version with both settings, a saved maxWorkers other
    than the default, with no maxConcurrentRuns saved yet, is copied to
    maxConcurrentRuns. That start is recorded whether or not anything was
    copied, so a maxWorkers saved later never becomes the run concurrency.

    A settings file that cannot be read is left as it is (it may be the
    person's to repair), so nothing is recorded until it can be read.
    """
    if settings_manager.is_set(RUN_CONCURRENCY_CARRIED_KEY) or settings_manager.file_unreadable:
        return
    updates: dict[str, Any] = {RUN_CONCURRENCY_CARRIED_KEY: True}
    if not settings_manager.is_set(MAX_CONCURRENT_RUNS_KEY) and settings_manager.is_set(MAX_WORKERS_KEY):
        workers = _whole_number(settings_manager.get(MAX_WORKERS_KEY), minimum=1)
        if workers is not None and workers != ExecutionSettings().max_workers:
            updates[MAX_CONCURRENT_RUNS_KEY] = workers
    settings_manager.set_many(updates)
    if MAX_CONCURRENT_RUNS_KEY in updates:
        logger.info(
            "Carried bionodulo.execution.maxWorkers=%d over to %s", updates[MAX_CONCURRENT_RUNS_KEY],
            MAX_CONCURRENT_RUNS_KEY,
        )


def apply_execution_settings(settings: Settings, settings_manager: SettingsManager, run_queue: RunQueue) -> None:
    """Make the execution settings the user saved take effect in the running engine.

    Called at start-up and after every settings save of a backend that runs
    workflows (the shared editor has no run queue and is left alone). The
    executor reads ``settings.execution`` for each run and the queue's limits
    apply at once, so nothing waits for a restart. A missing or invalid saved
    value of an ``execution`` field leaves the current one (from the config
    file, the environment or an earlier save); the history size and the run
    retention, which only the user sets, fall back to their defaults (100
    runs in memory; keep every run).
    """
    execution = settings.execution
    workers = _whole_number(settings_manager.get(MAX_WORKERS_KEY), minimum=1)
    if workers is not None:
        execution.max_workers = workers
    concurrent_runs = _whole_number(settings_manager.get(MAX_CONCURRENT_RUNS_KEY), minimum=1)
    if concurrent_runs is not None:
        execution.max_concurrent_runs = concurrent_runs
    content_hashing = settings_manager.get("bionodulo.execution.contentHashing")
    if content_hashing in ("fast", "strong", "off"):
        execution.content_hashing = content_hashing
    env_isolation = settings_manager.get("bionodulo.execution.envIsolation")
    if env_isolation in ("auto", "always", "off"):
        execution.env_isolation = env_isolation
    timeout = _whole_number(settings_manager.get("bionodulo.execution.timeoutSeconds"), minimum=1)
    if timeout is not None:
        execution.timeout_seconds = timeout

    run_queue.max_concurrent = execution.max_concurrent_runs
    run_queue.max_history = (
        _whole_number(settings_manager.get(QUEUE_HISTORY_SIZE_KEY), minimum=1) or DEFAULT_QUEUE_HISTORY_SIZE
    )
    run_queue.retention = _whole_number(settings_manager.get(RUN_RETENTION_KEY), minimum=0) or 0
