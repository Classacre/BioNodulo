"""FastAPI app factory for BioNodulo.

``create_app()`` builds the app. Importing this module builds nothing: the
module attribute ``app`` (``uvicorn server:app``) creates one app on first
access, so ``uvicorn server:create_app --factory`` no longer pays for, or
recovers runs into, a second app it then throws away.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from slowapi.extension import _rate_limit_exceeded_handler
from starlette.types import Scope

from bionodulo import __version__
from bionodulo.api.rate_limits import RateLimitExceeded, SlowAPIMiddleware, limiter
from bionodulo.api.routes import router
from bionodulo.api.routes.system_stats import prime_cpu_percent
from bionodulo.api.ai_routes import ai_router
from bionodulo.api.gates import (
    EditorLockdownMiddleware,
    HostGuard,
    OriginGuard,
    ProxyPrefixMiddleware,
    SharedSecretGate,
    TunnelExposureGuard,
    configured_hosts,
)
from bionodulo.api.log_masking import install_request_log_masking
from bionodulo.api.settings_routes import settings_router
from bionodulo.core.config import (
    CloudSettings,
    Settings,
    SettingsManager,
    apply_execution_settings,
    carry_over_run_concurrency,
    env_flag,
)
from bionodulo.core.events import EventHub
from bionodulo.core.paths import resolve_inside
from bionodulo.core.workspace import resolve_workspace_root
from bionodulo.execution.headless import build_executor
from bionodulo.execution.queue import RunQueue
from bionodulo.execution.run_store import RunStore
from bionodulo.nodes.registry import NodeRegistry

logger = logging.getLogger(__name__)

_IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"
_CATCH_ALL_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")


class ImmutableStaticFiles(StaticFiles):
    """Static files whose names carry a content hash, so they never change.

    Vite fingerprints every file it writes to web/dist/assets; a new build
    produces new names, which index.html (always revalidated) points to.
    """

    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        # Any web page can ask for a file here, and the lookup below asks the
        # disk before it compares: a path to another server never gets there.
        try:
            resolve_inside(path, Path(str(self.directory)))
        except (OSError, ValueError):
            return "", None
        return super().lookup_path(path)

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = _IMMUTABLE_CACHE_CONTROL
        return response


@asynccontextmanager
async def _app_lifespan(app: FastAPI) -> AsyncIterator[None]:
    prime_cpu_percent()
    # Pixi installation is surfaced via /api/host_status and handled by the
    # frontend. RunQueue workers still auto-start on first submit.
    # In shared-editor mode the run/collab infrastructure is not created, so all
    # of these are guarded with None checks.
    try:
        yield
    finally:
        run_queue: RunQueue | None = getattr(app.state, "run_queue", None)
        if run_queue is not None:
            try:
                await run_queue.shutdown()
            except Exception:
                logger.exception("Error shutting down the run queue")

        cloud_transfers = getattr(app.state, "cloud_transfers", None)
        if cloud_transfers is not None:
            try:
                cloud_transfers.shutdown()
            except Exception as exc:
                logger.warning("Error removing prepared archives: %s", exc)

        dependency_installer = getattr(app.state, "dependency_installer", None)
        if dependency_installer is not None:
            try:
                await dependency_installer.shutdown()
            except Exception as exc:
                logger.warning("Error shutting down dependency installer: %s", exc)

        tunnel_output = getattr(app.state, "collab_tunnel_output", None)
        if tunnel_output is not None:
            tunnel_output.cancel()
        tunnel_process = getattr(app.state, "collab_tunnel_process", None)
        if tunnel_process is not None and tunnel_process.returncode is None:
            try:
                tunnel_process.terminate()
                try:
                    await asyncio.wait_for(tunnel_process.wait(), timeout=3)
                except Exception:
                    tunnel_process.kill()
            except Exception as exc:
                logger.warning("Error stopping the collaboration tunnel: %s", exc)

        if not app.state.cloud_settings.editor_mode:
            from bionodulo.collab.yjs_native_handler import stop_room_cache_cleanup

            try:
                await stop_room_cache_cleanup()
            except Exception as exc:
                logger.warning("Error stopping Yjs room cleanup: %s", exc)


def create_app() -> FastAPI:
    # uvicorn has configured its loggers by the time it builds the app, in
    # every way the app is started (main.py, the desktop shell,
    # ``uvicorn server:app`` in the hosted editor).
    install_request_log_masking()
    cloud_settings = CloudSettings.from_env()
    editor_mode = cloud_settings.editor_mode

    app = FastAPI(
        title="BioNodulo",
        description="Visual bioinformatics workflow engine",
        version=__version__,
        lifespan=_app_lifespan,
    )
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.state.cloud_settings = cloud_settings

    # Request gates. Starlette runs the last-added middleware first, so a request
    # passes, outermost to innermost: HostGuard, OriginGuard, CORS,
    # ProxyPrefixMiddleware, then TunnelExposureGuard (local mode) or
    # EditorLockdownMiddleware and SharedSecretGate (editor mode), then SlowAPI.
    # Every path gate sits inside ProxyPrefixMiddleware so it judges the
    # normalised path, which a proxy prefix cannot disguise.
    app.add_middleware(SlowAPIMiddleware)
    if editor_mode:
        if cloud_settings.proxy_secret:
            app.add_middleware(
                SharedSecretGate,
                secret=cloud_settings.proxy_secret,
                exempt_http_paths=("/api/health", "/api/config"),
            )
        else:
            # FAIL-CLOSED: a shared, multi-tenant editor backend must never run
            # without its request gate. Refuse to boot rather than silently
            # serving the editing API ungated. Local dev can opt out explicitly.
            if not env_flag("BIONODULO_ALLOW_INSECURE_EDITOR"):
                raise RuntimeError(
                    "BIONODULO_EDITOR_MODE is set but BIONODULO_PROXY_SECRET is empty. "
                    "The shared editor backend refuses to run ungated. Set "
                    "BIONODULO_PROXY_SECRET, or BIONODULO_ALLOW_INSECURE_EDITOR=1 for "
                    "local development only."
                )
            logger.warning(
                "Editor mode running WITHOUT a proxy secret "
                "(BIONODULO_ALLOW_INSECURE_EDITOR set) — do NOT use in production."
            )
        # Code-loading and stateful routes are refused before the secret is
        # even checked, so they stay closed when the secret is absent.
        app.add_middleware(EditorLockdownMiddleware)
    else:
        app.add_middleware(TunnelExposureGuard)
    app.add_middleware(ProxyPrefixMiddleware)

    # CORS. A wildcard origin with credentials lets any website drive the API
    # via the user's browser, so honor --cors-origins (BIONODULO_CORS_ORIGINS)
    # and default to same-origin + local dev origins rather than "*".
    cors_env = os.environ.get("BIONODULO_CORS_ORIGINS", "").strip()
    if cors_env and cors_env != "*":
        cors_origins = [origin.strip() for origin in cors_env.split(",") if origin.strip()]
        cors_allow_credentials = True
    elif cors_env == "*":
        # Explicit opt-in to a wide-open API: browsers forbid "*" + credentials,
        # so credentials are disabled in that mode.
        cors_origins = ["*"]
        cors_allow_credentials = False
    else:
        host = os.environ.get("BIONODULO_HOST", "127.0.0.1")
        port = os.environ.get("BIONODULO_PORT", "8000")
        cors_origins = [
            f"http://{host}:{port}",
            f"http://localhost:{port}",
            f"http://127.0.0.1:{port}",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
        cors_allow_credentials = True
    cors_allow_origin_regex = (
        r"^http://(127\.0\.0\.1|localhost)(:\d+)?$" if env_flag("BIONODULO_CORS_ALLOW_LOOPBACK") else None
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=cors_allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_origin_regex=cors_allow_origin_regex,
    )

    # CORS only decides who may read a response: a foreign page can still open
    # a WebSocket and fire simple POSTs at this unauthenticated API. OriginGuard
    # refuses those, using the origins CORS was just given. It sits outside
    # CORS so a refused request reaches nothing, and inside HostGuard because
    # it trusts the Host header to name the app's own origin. The shared editor
    # is called server to server by the website proxy, and there the shared
    # secret already authenticates every request that can change anything.
    if not (editor_mode and cloud_settings.proxy_secret):
        app.add_middleware(
            OriginGuard,
            allowed_origins=cors_origins,
            allowed_origin_regex=cors_allow_origin_regex,
        )

    # Host-header allowlist against DNS rebinding: without it a web page can
    # rebind a hostname it controls to the loopback backend and drive this
    # unauthenticated API from the victim's browser (submitting a workflow is
    # local code execution). It is opt-in through BIONODULO_ALLOWED_HOSTS
    # ("localhost" for the loopback names, or a comma-separated list) because
    # reverse-proxied and Colab deployments see Host names the app cannot
    # predict; whoever launches the backend (the desktop shell) should set it.
    # The host of the app's own collaboration tunnel and of BIONODULO_PUBLIC_URL
    # are accepted on top, so a tunnel started later keeps working.
    allowed_hosts = configured_hosts()
    if allowed_hosts is not None:
        app.add_middleware(HostGuard, static_hosts=allowed_hosts)

    # In shared-editor mode the process is stateless and may run on a read-only
    # filesystem (AWS Lambda): its workspace is writable scratch under
    # BIONODULO_ROOT (point it at /tmp).
    project_dir = Path(__file__).resolve().parent
    workspace_root = resolve_workspace_root(project_dir)
    settings = Settings.from_env(workspace_root)
    settings.ensure_directories()

    # Node registry. In shared-editor mode we load BUILTINS ONLY — never load
    # arbitrary custom node code into the shared multi-tenant process.
    # The build manifests let the registry serve the whole catalogue and import
    # a node's module on first use, so nothing is imported here unless one of
    # them is missing or damaged, or BIONODULO_EAGER_BUILTINS=1 asks for every
    # class.
    registry = NodeRegistry()
    if not registry.has_index() or os.environ.get("BIONODULO_EAGER_BUILTINS") == "1":
        registry.load_builtin_nodes()
    else:
        registry.warn_if_index_is_stale()
    if not editor_mode:
        registry.load_custom_nodes(settings.custom_nodes_dir)

    # Event hub (must be created before run_queue for emit callback)
    event_hub = EventHub()
    # Settings manager (both modes)
    settings_manager = SettingsManager(settings.settings_file, persistent=not editor_mode)

    # Common app state (both modes)
    app.state.settings = settings
    app.state.node_registry = registry
    app.state.event_hub = event_hub
    app.state.settings_manager = settings_manager
    app.state.rate_limiter = None  # lazily created by collab module

    if editor_mode:
        # Stateless shared editor backend: serve node schemas + the stateless
        # editing endpoints only. No run queue / executor / run store / collab
        # — nothing per-user or that runs user workflows.
        app.state.run_queue = None
        app.state.collab_temporary_invites = {}
        app.state.collab_public_url = None
        app.state.collab_tunnel_process = None
        app.state.collab_tunnel_provider = None
        app.state.collab_tunnel_url = None
    else:
        # Run queue
        executor = build_executor(settings.project_root, settings=settings, registry=registry)

        # Durable run store so the queue survives restarts.
        try:
            run_store: RunStore | None = RunStore(settings.runs_dir / "runs.db")
        except Exception:
            logger.exception("Failed to open run store; running without persistence")
            run_store = None

        run_queue = RunQueue(executor=executor, emit=event_hub.publish, store=run_store)
        # Before recovery, so it loads as much history as the user keeps.
        carry_over_run_concurrency(settings_manager)
        apply_execution_settings(settings, settings_manager, run_queue)
        if run_store is not None:
            try:
                summary = run_queue.recover()
                if summary.get("interrupted") or summary.get("restored"):
                    logger.info(
                        "Run store recovery: %d restored, %d interrupted",
                        summary.get("restored", 0),
                        len(summary.get("interrupted", [])),
                    )
            except Exception:
                logger.exception("Run store recovery failed")

        app.state.run_queue = run_queue

        # Temporary invite-token rooms. Process-local by design.
        app.state.collab_temporary_invites = {}
        app.state.collab_public_url = None
        app.state.collab_tunnel_process = None
        app.state.collab_tunnel_provider = None
        app.state.collab_tunnel_url = None

    app.include_router(router, prefix="/api")
    app.include_router(settings_router, prefix="/api")
    app.include_router(ai_router, prefix="/api")
    if not editor_mode:
        # EditorLockdownMiddleware refuses every one of these routes and every
        # WebSocket in editor mode, so the shared editor never loads the
        # collaboration stack (sqlalchemy, pycrdt, casbin) at all.
        from bionodulo.api.auth_routes import auth_router
        from bionodulo.api.collab_routes import collab_api_router
        from bionodulo.api.collab_runtime_routes import collab_runtime_router
        from bionodulo.api.websocket import websocket_router
        from bionodulo.collab.yjs_native_handler import yjs_router

        app.include_router(auth_router, prefix="/api")
        app.include_router(collab_runtime_router, prefix="/api")
        app.include_router(collab_api_router, prefix="/api")
        app.include_router(websocket_router)
        app.include_router(yjs_router)

    # Static files (frontend)
    web_dist = Path(__file__).parent / "web" / "dist"
    web_assets = web_dist / "assets"
    if web_dist.exists():
        index_file = web_dist / "index.html"
        frontend_build_complete = index_file.exists() and web_assets.exists()
        if web_assets.exists():
            app.mount("/assets", ImmutableStaticFiles(directory=web_assets), name="assets")

        dist_root = web_dist.resolve()

        # Registered for every method: a GET-only catch-all made any other
        # request to an API path that no route serves answer 405, not 404.
        @app.api_route("/{path:path}", methods=list(_CATCH_ALL_METHODS))
        async def serve_spa(request: Request, path: str) -> Response:
            # Every router is mounted under /api or /ws, so a path there that
            # reached this catch-all matched no route (or none for this method).
            if path in ("api", "ws") or path.startswith(("api/", "ws/")):
                raise HTTPException(status_code=404, detail="Not found")
            if request.method not in ("GET", "HEAD"):
                raise HTTPException(status_code=405, detail="Method Not Allowed", headers={"Allow": "GET, HEAD"})
            if path == "assets" or path.startswith("assets/"):
                raise HTTPException(
                    status_code=404,
                    detail="Frontend assets are missing. Run 'cd web && npm run build'.",
                )
            if index_file.exists() and not frontend_build_complete:
                return PlainTextResponse(
                    "Frontend build incomplete: web/dist/assets is missing. "
                    "Run 'cd web && npm run build' before starting BioNodulo.",
                    status_code=503,
                )
            if "/" not in path and path.lower() != "index.html":
                # Files Vite copies to the top of web/dist, such as
                # favicon.svg. Windows reads a name like "..\\server.py" or
                # "\\\\host\\share\\x" as a path: resolve_inside refuses both, the
                # second before the disk is asked; the parent check refuses
                # what lies deeper in the build. The shell is left to the
                # no-cache answer below in any letter case, which a
                # case-insensitive file system would otherwise serve here. A
                # name the file system cannot even look up (longer than it
                # allows) is no file, so it gets the shell as well.
                try:
                    candidate = resolve_inside(path, web_dist)
                    is_top_level_file = candidate.is_file() and candidate.parent == dist_root
                except (OSError, ValueError):
                    is_top_level_file = False
                if is_top_level_file:
                    return FileResponse(candidate)
            if frontend_build_complete:
                # The shell names the current hashed asset files, so it must
                # always be revalidated while those assets are cached forever.
                return FileResponse(index_file, headers={"Cache-Control": "no-cache"})
            return PlainTextResponse("Frontend not built. Run 'cd web && npm run build'.", status_code=404)

    return app


def __getattr__(name: str) -> Any:
    # ``uvicorn server:app`` (the website's editor image) reads this attribute.
    # Build that one app on first access and keep it, instead of at import.
    if name == "app":
        try:
            application = create_app()
        except AttributeError as exc:
            # uvicorn reads a module attribute with getattr and reports any
            # AttributeError as 'Attribute "app" not found', dropping this one.
            raise RuntimeError("create_app() failed") from exc
        globals()["app"] = application
        return application
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
