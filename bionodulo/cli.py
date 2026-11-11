"""The ``bionodulo`` command: parse options, export them to the app, start Uvicorn."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import uvicorn

from bionodulo.core.workspace import default_workspace_root, project_root


def dump_effective_config() -> None:
    """Print the resolved settings as redacted JSON; server never starts."""
    from bionodulo.core.config import Settings

    settings = Settings.from_env()
    print(json.dumps(settings.effective_dump(), indent=2, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser(description="BioNodulo - Visual bioinformatics pipelines")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port to bind (default: 8000)")
    parser.add_argument("--project-root", type=Path, default=None, help="Project/workspace root directory")
    parser.add_argument("--config", type=Path, default=None, help="Path to config YAML file")
    parser.add_argument("--dev", action="store_true", help="Enable development mode with auto-reload")
    parser.add_argument("--tls-keyfile", type=Path, default=None, help="Path to TLS key file for HTTPS")
    parser.add_argument("--tls-certfile", type=Path, default=None, help="Path to TLS certificate file for HTTPS")
    parser.add_argument(
        "--cors-origins",
        type=str,
        default=None,
        help="CORS allowed origins (comma-separated; defaults to BIONODULO_CORS_ORIGINS or local origins)",
    )
    parser.add_argument("--dump-config", action="store_true", help="Print resolved settings (secrets redacted) and exit")
    args = parser.parse_args()

    # The app reads its options from the environment, which a --dev reload
    # child process inherits.
    app_dir = project_root()
    root = args.project_root.resolve() if args.project_root else default_workspace_root(app_dir)
    os.environ["BIONODULO_ROOT"] = str(root)
    if args.config:
        os.environ["BIONODULO_CONFIG"] = str(args.config.resolve())
    os.environ["BIONODULO_HOST"] = args.host
    os.environ["BIONODULO_PORT"] = str(args.port)
    if args.cors_origins is not None:
        os.environ["BIONODULO_CORS_ORIGINS"] = args.cors_origins

    if args.dump_config:
        dump_effective_config()
        return

    print(f"""
    =========================================
     BioNodulo
     Visual bioinformatics pipelines
    =========================================
     Host:    {args.host}:{args.port}
     Root:    {root}
     Mode:    real execution with isolated environments
    =========================================
    Open http://{args.host}:{args.port} in your browser
    """)

    tls = bool(args.tls_keyfile and args.tls_certfile)
    uvicorn.run(
        "server:create_app",
        host=args.host,
        port=args.port,
        factory=True,
        reload=args.dev,
        reload_dirs=[str(app_dir)] if args.dev else None,
        log_level="info",
        ssl_keyfile=str(args.tls_keyfile) if tls else None,
        ssl_certfile=str(args.tls_certfile) if tls else None,
    )
