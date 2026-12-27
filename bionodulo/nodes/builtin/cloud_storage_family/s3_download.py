"""AWS CLI 2.36.2 S3 download contract."""
from __future__ import annotations

import asyncio
import http.client
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from bionodulo.core.downloads import broke_off, pieces
from bionodulo.core.paths import step_path, step_path_refusal
from bionodulo.execution.errors import NodeError
from bionodulo.execution.subprocess_runner import sanitized_parent_env

from .adapter import (
    NO_CREDENTIALS_MESSAGE,
    S3BaseNode,
    extra_args,
    node_output_dir,
    normalized_local_path,
    redacted_command,
    require_returncode,
    required_text,
    run_command,
    s3_uri,
    validate_bucket,
)

# How long a question for the version of an object may take. The step can go on without the answer.
ASK_TIMEOUT_S = 15
# The AWS CLI takes such a value for a file or a page to read the real value from.
READ_FROM_ELSEWHERE = re.compile(r"\s*(?:fileb?|https?)://", re.IGNORECASE)

# Single-stream TCP over a long-fat path (e.g. cross-continent to an
# open-data bucket) saturates around 15 MB/s regardless of host bandwidth;
# ranged parallel streams restore line rate, matching aws-cli behaviour.
PARALLEL_THRESHOLD_BYTES = 256 * 1024 * 1024
PARALLEL_STREAMS = 8

# These change only what the AWS CLI prints or whether it signs, so a download
# without credentials may leave them out.
HARMLESS_WITHOUT_CLI = {"--only-show-errors", "--no-progress", "--quiet", "--no-sign-request"}

# Short, with what to do first: the editor cuts a failure message at 300
# characters, and the engine puts the step's name in front.
REFUSED_MESSAGE = (
    "The bucket refused the download. If it is public, check 'bucket' and 'key'. If not, use a computer where "
    "the AWS CLI is signed in: there is none here, so no credentials were sent. A cloud run has no AWS credentials."
)


class S3DownloadNode(S3BaseNode):
    """Download one S3 object with ``aws s3 cp`` and verify the artifact."""

    NODE_ID = "s3_download"
    DISPLAY_NAME = "S3 Download"
    DESCRIPTION = "Download one Amazon S3 object to a verified local workflow file using AWS CLI 2.36.2."
    SEARCH_ALIASES = [*S3BaseNode.SEARCH_ALIASES, "download", "fetch", "aws s3 cp"]
    RETURN_TYPES = ("FILE", "JSON")
    RETURN_NAMES = ("local_path", "metadata")
    CACHE_VERSION = "2.36.2-quotedkey"
    UPSTREAM_SOURCE = "awscli/customizations/s3 cp command"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "bucket": ("STRING", {"description": "Bare S3 bucket name"}),
                "key": ("STRING", {"description": "Source object key"}),
                "local_path": (
                    "STRING",
                    {"description": "File name for the download inside the step folder, e.g. reads/sample.fq.gz"},
                ),
            },
            "optional": cls.common_input_types(),
            "hidden": {},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        for field in ("bucket", "key", "local_path"):
            error = required_text(inputs, field, cls.DISPLAY_NAME)
            if error:
                return error
        # The object is written to a file inside the step's own folder.
        refusal = step_path_refusal("local_path", str(inputs.get("local_path")))
        if refusal is not None:
            return refusal
        local_path = normalized_local_path(inputs.get("local_path"), inputs.get("_working_dir"))
        if local_path.exists() and local_path.is_dir():
            return "S3 Download local_path must name a file, not a directory"
        return cls.validate_common(inputs)

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> Any:
        """The version of the object that is in the bucket now, so that a stored download counts only for that one.

        NaN when nobody says: the step then downloads. The AWS CLI of the
        workflow's environment is not asked, because no step runs yet.
        """
        bucket, key = str(inputs.get("bucket") or "").strip(), str(inputs.get("key") or "").strip().lstrip("/")
        if not key or validate_bucket(bucket) is not True or cls.validate_common(inputs) is not True:
            return float("nan")
        if cls._truthy(inputs.get("anonymous")) or shutil.which("aws") is None:
            version = cls._version_of_public_object(bucket, key)
        else:
            version = cls._version_by_cli(bucket, key, inputs)
        return version or float("nan")

    @classmethod
    def _version_of_public_object(cls, bucket: str, key: str) -> str | None:
        try:
            request = urllib.request.Request(cls._public_url(bucket, key), method="HEAD")
            with urllib.request.urlopen(request, timeout=ASK_TIMEOUT_S) as response:
                etag = response.headers.get("ETag")
        except (OSError, ValueError, http.client.HTTPException):
            return None
        return str(etag) if etag else None

    @classmethod
    def _version_by_cli(cls, bucket: str, key: str, inputs: dict[str, Any]) -> str | None:
        if READ_FROM_ELSEWHERE.match(key):
            return None
        command = ["aws", "s3api", "head-object", f"--bucket={bucket}", f"--key={key}", "--output=json"]
        # Without extra_args: they are options of another command.
        cls.append_common_args(command, {**inputs, "extra_args": ""})
        try:
            answer = subprocess.run(  # noqa: S603 - an argument list, checked above
                command, env=sanitized_parent_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=ASK_TIMEOUT_S,
            )
            etag = json.loads(answer.stdout).get("ETag") if answer.returncode == 0 else None
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            return None
        return str(etag) if etag else None

    @staticmethod
    def _public_url(bucket: str, key: str) -> str:
        # Quoted, or "#", "?" and "%" in a key would ask for another object.
        return f"https://{bucket}.s3.amazonaws.com/{urllib.parse.quote(key, safe='/~')}"

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        command = [
            "aws",
            "s3",
            "cp",
            s3_uri(inputs.get("bucket"), inputs.get("key")),
            str(normalized_local_path(inputs.get("local_path"), inputs.get("_working_dir"))),
        ]
        return cls.append_common_args(command, inputs)

    @classmethod
    def _cli_only_refusal(cls, inputs: dict[str, Any]) -> str | None:
        """Why a download without the AWS CLI would ignore something the step asks for, or None."""
        profile = str(inputs.get("profile", "") or "").strip()
        if profile and not cls._truthy(inputs.get("anonymous")):
            return f"'profile' {profile!r} needs the AWS CLI, and there is none here. Empty it for a public object."
        for argument in extra_args(inputs.get("extra_args", "")):
            if argument not in HARMLESS_WITHOUT_CLI:
                # The name only: a value written with "=" can be a key.
                return f"'extra_args' {argument.split('=', 1)[0]!r} needs the AWS CLI, and there is none here. Remove it."
        return None

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        context = kwargs.pop("context", None)
        output_dir = node_output_dir(self, context)
        run_inputs = {**kwargs, "_working_dir": str(output_dir)}
        validation = self.__class__.VALIDATE_INPUTS(run_inputs)
        if validation is not True:
            raise ValueError(f"Input validation failed: {validation}")
        # Again with links followed, before any folder for it is made.
        requested = str(kwargs.get("local_path"))
        try:
            local_path = step_path(output_dir, requested)
        except ValueError as exc:
            raise ValueError(
                "Input validation failed: Input 'local_path' must be a relative name inside the step's own "
                f"folder: {requested!r} {exc}"
            ) from exc
        run_inputs["local_path"] = str(local_path)

        # A step that runs in the workflow's environment has the AWS CLI there,
        # also when the app's own PATH has none.
        on_path = shutil.which("aws") is not None
        use_cli = on_path or bool(getattr(context, "env_prefix", None))
        if not use_cli:
            refusal = self._cli_only_refusal(run_inputs)
            if refusal is not None:
                raise NodeError(refusal)

        local_path.parent.mkdir(parents=True, exist_ok=True)
        transfer_path = local_path.with_name(f".{local_path.name}.bionodulo-part")
        transfer_path.unlink(missing_ok=True)

        transport = "aws-cli"
        no_credentials: NodeError | None = None
        if use_cli:
            command = self.__class__.render_command({**run_inputs, "local_path": str(transfer_path)})
            try:
                result = await run_command(command, output_dir, context)
            except NodeError as exc:
                transfer_path.unlink(missing_ok=True)
                # With no aws on the app's own PATH a public object is fetched
                # without credentials; that stays so when the environment's AWS
                # CLI finds none and nothing the step asks for needs it.
                if (
                    on_path
                    or str(exc) != NO_CREDENTIALS_MESSAGE
                    or self._cli_only_refusal(run_inputs) is not None
                ):
                    raise
                no_credentials = exc
            except Exception:
                transfer_path.unlink(missing_ok=True)
                raise
            else:
                returncode = require_returncode(result, self.DISPLAY_NAME)
                if returncode != 0:
                    transfer_path.unlink(missing_ok=True)
                    stderr = str(result.get("stderr", ""))
                    raise RuntimeError(f"S3 Download failed (exit {returncode}): {stderr[:500]}")
        if not use_cli or no_credentials is not None:
            # Hosts without the AWS CLI (e.g. OCI workers downloading public
            # open-data buckets) still work: anonymous HTTPS against the
            # bucket's endpoint. Large objects fetch as parallel ranged
            # streams; authenticated buckets keep requiring the CLI path.
            transport = "https-anonymous"
            bucket = str(run_inputs.get("bucket", "") or "").strip()
            key = str(run_inputs.get("key", "") or "").strip().lstrip("/")
            url = self._public_url(bucket, key)
            try:
                # The whole HTTP fetch (HEAD, ranged streams, reassembly) runs
                # in a worker thread: this node's run() is async-declared, so
                # awaiting the blocking fetch inline parked the server's event
                # loop for the entire multi-hour transfer (observed live on a
                # 467 GB object).
                await asyncio.to_thread(self._fetch_https_anonymous, url, transfer_path)
                result = {"returncode": 0, "stdout": "", "stderr": ""}
            except Exception as exc:
                for part in transfer_path.parent.glob(f"{transfer_path.name}.part*"):
                    part.unlink(missing_ok=True)
                transfer_path.unlink(missing_ok=True)
                refused = isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403)
                if refused and no_credentials is not None:
                    raise no_credentials from exc
                if refused and not self._truthy(run_inputs.get("anonymous")):
                    raise NodeError(REFUSED_MESSAGE) from exc
                why = "no AWS credentials" if no_credentials is not None else "aws CLI not installed on this host"
                raise RuntimeError(f"S3 Download anonymous HTTPS failed ({why}): {exc}") from exc
        if not transfer_path.is_file():
            raise RuntimeError("S3 Download exited successfully but did not create the requested file")
        transfer_path.replace(local_path)

        uri = s3_uri(run_inputs.get("bucket"), run_inputs.get("key"))
        metadata = {
            "operation": "download",
            "aws_cli_version": self.VERSION,
            "transport": transport,
            "bucket": str(run_inputs.get("bucket", "") or "").strip(),
            "key": str(run_inputs.get("key", "") or "").strip().lstrip("/"),
            "s3_uri": uri,
            "local_path": str(local_path),
            "size_bytes": local_path.stat().st_size,
            "command": redacted_command(command) if transport == "aws-cli" else url,
            "returncode": 0,
            "stdout": result.get("stdout", ""),
            "stderr": result.get("stderr", ""),
        }
        metadata_path = output_dir / "download_metadata.json"
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return {"outputs": {"local_path": str(local_path), "metadata": str(metadata_path)}}

    RANGE_MAX_RETRIES = 3

    @classmethod
    def _fetch_https_anonymous(cls, url: str, transfer_path: Any) -> None:
        """Fetch an object over anonymous HTTPS; blocking, so call in a thread.

        HEAD determines the size; objects above the parallel threshold split
        into ranged streams fetched concurrently (each with retry and resume),
        then reassemble into the transfer path. Runs entirely on blocking IO
        and may take hours for very large objects.
        """
        request = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(request, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
        streams = 1
        if total > PARALLEL_THRESHOLD_BYTES:
            streams = PARALLEL_STREAMS
        part_paths = []
        if streams == 1:
            cls._fetch_range_resumable(url, 0, None, transfer_path, total or None)
            return
        chunk = total // streams + 1
        ranges = [
            (offset, min(offset + chunk, total) - 1)
            for offset in range(0, total, chunk)
        ]
        with ThreadPoolExecutor(max_workers=streams) as pool:
            futures = []
            for index, (start, end) in enumerate(ranges):
                part = transfer_path.with_name(f"{transfer_path.name}.part{index:03d}")
                part_paths.append(part)
                futures.append(
                    pool.submit(cls._fetch_range_resumable, url, start, end, part)
                )
            for future in futures:
                future.result()
        with open(transfer_path, "wb") as out:
            for part in part_paths:
                with open(part, "rb") as src:
                    while True:
                        block = src.read(1024 * 1024)
                        if not block:
                            break
                        out.write(block)
                part.unlink(missing_ok=True)

    @classmethod
    def _fetch_range_resumable(
        cls, url: str, start: int, end: int | None, destination: Any, whole: int | None = None
    ) -> None:
        """Fetch a range with per-stream retry and byte-level resume.

        A connection can end early without an error, so each answer is
        compared with the length it announces, and what is there with the size
        of the range. Without an *end* that is the size of the *whole* object,
        None when the server did not name it.

        An answer other than 206 is the object from its start, whatever was
        asked for. It must not be put behind an earlier part: the total could
        fit all the same.

        Large cross-continent transfers stall momentarily; a single
        socket timeout on a multi-GB stream must not kill the whole
        parallel download (it did: the 467 GB campaign POD5 lost one
        range after 2.5 h and took the entire e4 leg with it).
        """
        import time as _time

        wanted = whole if end is None else end - start + 1
        for attempt in range(cls.RANGE_MAX_RETRIES):
            try:
                # If a partial file exists, resume from its current size.
                offset = 0
                try:
                    offset = os.path.getsize(destination)
                except OSError:
                    pass
                if offset and offset == wanted:
                    return  # already complete
                resume_start = start + offset
                headers = (
                    {"Range": f"bytes={resume_start}-{end}"}
                    if end is not None
                    else ({"Range": f"bytes={resume_start}-"} if offset > 0 else {})
                )
                request = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(request, timeout=300) as resp:
                    goes_on = resp.status == 206
                    if start and not goes_on:
                        raise ValueError("The server sent the file from its start instead of the part that was asked for")
                    with open(destination, "ab" if offset and goes_on else "wb") as out:
                        for block in pieces(resp, url):
                            out.write(block)
                held = os.path.getsize(destination)
                if wanted is None or held == wanted:
                    return
                if held < wanted:
                    raise broke_off(url, held, wanted)
                os.unlink(destination)  # The object was replaced meanwhile, or the server does not know ranges.
                raise ValueError(f"{held:,} bytes came instead of {wanted:,}")
            except Exception:
                if attempt == cls.RANGE_MAX_RETRIES - 1:
                    raise
                _time.sleep(5 * (attempt + 1))  # linear backoff
