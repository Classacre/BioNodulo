"""The ``bionodulo`` command: parse options, export them to the app, start Uvicorn."""

from __future__ import annotations

import argparse
import io
import json
import os
import signal
import sys
import threading
from pathlib import Path

import uvicorn

from bionodulo.core.workspace import default_workspace_root, project_root

# How long requests get to finish once the program that started the server is
# gone or asks it to stop. The desktop app ends the server by force after ten
# seconds, and the runs need the rest of them to stop their tools.
_REQUESTS_END_WITHIN_SECONDS = 3


def _trust_the_servers_of_today() -> None:
    """On a Mac, take the list of certificate authorities from certifi.

    Python finds ``/etc/ssl/cert.pem`` there, and that list lacks newer
    authorities: every download from the UCSC genome server failed. The tools
    of the steps inherit the setting. One that is set already stays.
    """
    if sys.platform != "darwin" or os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return
    import certifi

    os.environ["SSL_CERT_FILE"] = certifi.where()


def dump_effective_config() -> None:
    """Print the resolved settings as redacted JSON; server never starts."""
    from bionodulo.core.config import Settings

    settings = Settings.from_env()
    print(json.dumps(settings.effective_dump(), indent=2, sort_keys=True))


def _print_what_the_output_cannot_show() -> None:
    """Escape letters the output has no code for instead of failing on them.

    On Windows a pipe or a file takes the code page of the system, and the
    workspace path that is printed at the start holds the person's name.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")


def _stop_when_stdin_closes() -> None:
    """Stop the server as SIGTERM does once standard input reaches its end.

    The desktop app holds the other end of that pipe and writes nothing to it.
    The system closes it when the app is gone, also when it crashed or was
    killed, and on macOS and Linux nothing else tells a process that the one
    which started it has ended.
    """
    # Moved aside, to a copy no tool inherits: a tool that reads its standard
    # input must find it empty, not wait on this pipe.
    lifeline = os.dup(0)
    empty = os.open(os.devnull, os.O_RDONLY)
    os.dup2(empty, 0)
    os.close(empty)

    def wait() -> None:
        try:
            while os.read(lifeline, 4096):
                pass
        except OSError:
            pass
        signal.raise_signal(signal.SIGTERM)

    threading.Thread(target=wait, name="stop-when-stdin-closes", daemon=True).start()


def main() -> None:
    _print_what_the_output_cannot_show()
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
    parser.add_argument(
        "--stop-when-stdin-closes",
        action="store_true",
        help="Stop the server when standard input ends: for a program that starts it and must not leave it behind",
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
    _trust_the_servers_of_today()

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

    if args.stop_when_stdin_closes:
        _stop_when_stdin_closes()

    tls = bool(args.tls_keyfile and args.tls_certfile)
    uvicorn.run(
        "server:create_app",
        host=args.host,
        port=args.port,
        factory=True,
        reload=args.dev,
        reload_dirs=[str(app_dir)] if args.dev else None,
        log_level="info",
        timeout_graceful_shutdown=_REQUESTS_END_WITHIN_SECONDS if args.stop_when_stdin_closes else None,
        ssl_keyfile=str(args.tls_keyfile) if tls else None,
        ssl_certfile=str(args.tls_certfile) if tls else None,
    )
