"""Shared AWS CLI 2.36.2 contracts for S3 operations."""
from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Any, ClassVar

from bionodulo.execution.errors import NodeError
from bionodulo.execution.subprocess_runner import CommandExecutionError, run_subprocess
from bionodulo.nodes.base import BaseNode


AWS_CLI_GIT_URL = "https://github.com/aws/aws-cli.git"
AWS_CLI_GIT_COMMIT = "f656cacd23b2ceb815189546245da99857c5c3a3"
SENSITIVE_AWS_OPTIONS = {
    "--sse-c-key",
    "--sse-c-copy-source-key",
    "--cli-input-json",
    "--cli-input-yaml",
}
DISALLOWED_S3_CP_OPTIONS = {
    "--dryrun",
    "--recursive",
}
# Options that send the transfer somewhere other than the bucket and the
# account the node names: another server, other credentials, or a connection
# whose certificate is not checked.
REDIRECTING_AWS_OPTIONS = {
    "--endpoint-url",
    "--profile",
    "--ca-bundle",
    "--no-verify-ssl",
    "--cli-input-json",
    "--cli-input-yaml",
}
# Options that write what the CLI sends into the run's log: --debug prints
# every request with its headers, among them the session token.
LOGGING_AWS_OPTIONS = {
    "--debug",
}
# Options of aws s3 cp and of the aws command that take no value. Any other
# option is read as taking the word after it, so a bare word anywhere else is
# a second source or target.
FLAG_ONLY_AWS_OPTIONS = {
    "--quiet",
    "--only-show-errors",
    "--no-progress",
    "--follow-symlinks",
    "--no-follow-symlinks",
    "--no-guess-mime-type",
    "--force-glacier-transfer",
    "--ignore-glacier-warnings",
    "--no-sign-request",
    "--no-verify-ssl",
    "--no-paginate",
    "--no-cli-pager",
    "--cli-auto-prompt",
    "--no-cli-auto-prompt",
    "--debug",
    "--dryrun",
    "--recursive",
}
# The bucket becomes the host name <bucket>.s3.amazonaws.com of the anonymous
# download: a bucket name holds only what S3 allows (legacy names included),
# so it can never name another host.
# Real aws s3 cp options that are also the start of a longer sensitive option:
# argparse takes an exact name as itself, not as an abbreviation.
EXACT_OPTIONS_SHADOWING_SENSITIVE = {"--sse", "--sse-c", "--sse-c-copy-source"}
# What the AWS CLI prints when it finds no credentials, or not the profile the
# step names. It exits with 1 or 255, as it does for other errors.
_NO_CREDENTIALS_RE = re.compile(
    r"unable to locate credentials|config profile \(.*\) could not be found", re.IGNORECASE
)
# At most 270 characters: the editor cuts a failure message at 300, and the
# engine puts the step's name in front.
NO_CREDENTIALS_MESSAGE = (
    "No AWS credentials found. For a public bucket, turn on 'anonymous'. Otherwise run this step on a computer "
    "where the AWS CLI is signed in ('profile' picks another sign-in). AWS_ variables are not passed on to steps, "
    "and a cloud run has no AWS credentials of its own."
)
# The AWS CLI replaces an option value that starts with file:// or fileb:// by
# the content of that file of the computer, and so it does behind "key@=".
# The key of an encrypted object is the exception: a binary one can be given in
# no other way, and S3 neither stores it nor hands it on.
KEY_FILE_OPTIONS = {"--sse-c-key", "--sse-c-copy-source-key"}
_VALUE_FROM_FILE_RE = re.compile(r"(?:^|^--?[\w-]+=|@=.*?)[\s\"']*fileb?://", re.IGNORECASE | re.DOTALL)
_BUCKET_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,254}")
S3_STORAGE_CLASSES = (
    "STANDARD",
    "REDUCED_REDUNDANCY",
    "STANDARD_IA",
    "ONEZONE_IA",
    "INTELLIGENT_TIERING",
    "GLACIER",
    "DEEP_ARCHIVE",
    "GLACIER_IR",
)


def node_output_dir(node: BaseNode, context: Any) -> Path:
    base = Path(getattr(context, "node_dir", ".") if context else ".")
    output_dir = base / node.NODE_ID
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def required_text(inputs: dict[str, Any], field: str, display_name: str) -> str | None:
    if not str(inputs.get(field, "") or "").strip():
        return f"{display_name} requires {field}"
    return None


def validate_bucket(value: Any) -> bool | str:
    bucket = str(value or "").strip()
    if bucket.startswith("s3://") or "/" in bucket or any(char.isspace() for char in bucket):
        return "S3 bucket must be a bare bucket name without s3://, slashes, or whitespace"
    if not _BUCKET_RE.fullmatch(bucket):
        return "S3 bucket names hold only letters, digits, '.', '-' and '_'"
    return True


def may_name(option: str, names: set[str]) -> bool:
    """Whether the AWS CLI could read ``option`` as one of ``names``.

    The AWS CLI's argparse accepts any unambiguous start of a long option
    (``--endpoint`` is ``--endpoint-url``, ``--prof`` is ``--profile``), so an
    option names every option it is the start of. An ambiguous start is an
    error in the CLI; counting it here only refuses it earlier.
    """
    return option in names or (
        option.startswith("--") and len(option) > 2 and any(name.startswith(option) for name in names)
    )


def value_from_file_refusal(display_name: str, field: str, argument: str) -> str | None:
    """Why *argument* would send the content of a file of this computer to S3, or None."""
    if _VALUE_FROM_FILE_RE.search(argument) is None:
        return None
    return (
        f"{display_name} {field} may not hold a value that starts with file:// or fileb://: the AWS CLI would send "
        "the content of that file. Write the value itself"
    )


def extra_args_refusal(display_name: str, arguments: list[str]) -> str | None:
    """Why ``aws s3 cp`` arguments would send the transfer elsewhere, or None.

    Refused: a value the CLI would read from a file of the computer, an option
    of ``REDIRECTING_AWS_OPTIONS`` or ``LOGGING_AWS_OPTIONS``
    or any abbreviation of one (also written ``--option=value``), an ``s3://`` location, ``-`` and
    ``--``, and a bare word that is not the value of the option before it (a
    second source or target). An abbreviation of a flag-only option takes no
    value either.
    """
    value_expected = False
    key_expected = False
    for argument in arguments:
        option = argument.split("=", 1)[0].lower()
        from_file = value_from_file_refusal(display_name, "extra_args", argument)
        if from_file is not None and not key_expected and option not in KEY_FILE_OPTIONS:
            return from_file
        key_expected = argument in KEY_FILE_OPTIONS
        if argument.startswith("-") and argument not in ("-", "--"):
            if may_name(option, REDIRECTING_AWS_OPTIONS):
                return (
                    f"{display_name} extra_args may not use {option}: it sends the transfer to another server, "
                    "with other credentials or without checking the server's certificate"
                )
            if may_name(option, LOGGING_AWS_OPTIONS):
                return (
                    f"{display_name} extra_args may not use {option}: it writes every request, with the "
                    "session token among its headers, into the run's log"
                )
            value_expected = "=" not in argument and not may_name(option, FLAG_ONLY_AWS_OPTIONS)
            continue
        if argument in ("-", "--") or argument.lower().startswith("s3://") or not value_expected:
            return (
                f"{display_name} extra_args may not name a second source or target ({argument!r}); "
                "the node names the object and the file itself"
            )
        value_expected = False
    return None


def s3_uri(bucket: Any, key: Any) -> str:
    bucket_text = str(bucket or "").strip()
    key_text = str(key or "").strip().lstrip("/")
    return f"s3://{bucket_text}/{key_text}"


def extra_args(value: Any) -> list[str]:
    text = str(value or "").strip()
    return shlex.split(text) if text else []


def normalized_local_path(value: Any, base_dir: str | Path | None = None) -> Path:
    path = Path(str(value or "")).expanduser()
    if path.is_absolute():
        return path.resolve(strict=False)
    base = Path(base_dir).expanduser() if base_dir is not None else Path.cwd()
    return (base / path).resolve(strict=False)


def require_returncode(result: dict[str, Any], display_name: str) -> int:
    returncode = result.get("returncode")
    if isinstance(returncode, bool) or not isinstance(returncode, int):
        raise RuntimeError(f"{display_name} runner did not report an integer return code")
    return returncode


def redacted_command(command: list[str]) -> list[str]:
    redacted = list(command)
    redact_next = False
    for index, token in enumerate(redacted):
        if redact_next:
            redacted[index] = "[REDACTED]"
            redact_next = False
            continue
        option = token.split("=", 1)[0]
        if option not in EXACT_OPTIONS_SHADOWING_SENSITIVE and may_name(option, SENSITIVE_AWS_OPTIONS):
            if "=" in token:
                redacted[index] = f"{option}=[REDACTED]"
            else:
                redact_next = True
    return redacted


async def run_command(command: list[str], cwd: Path, context: Any) -> dict[str, Any]:
    try:
        if context is not None and hasattr(context, "run_command"):
            return await context.run_command(command, cwd=str(cwd))
        return await run_subprocess(command, cwd=cwd)
    except CommandExecutionError as exc:
        if _NO_CREDENTIALS_RE.search(exc.stderr_tail):
            raise NodeError(NO_CREDENTIALS_MESSAGE) from exc
        raise


class S3BaseNode(BaseNode):
    """Common AWS CLI metadata and options."""

    @staticmethod
    def _truthy(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value if value is not None else "").strip().lower() in {"true", "1", "yes", "on"}

    CATEGORY = "storage"
    ONLINE_SERVICE = "Amazon S3"
    SEARCH_ALIASES: ClassVar[list[str]] = ["s3", "aws", "cloud storage", "object storage", "bucket"]
    REQUIRES_EXTERNAL_TOOLS = True
    REQUIRED_EXECUTABLES = ["aws"]
    REQUIRED_CONDA_PACKAGES = ["awscli"]
    VERSION = "2.36.2"
    GIT_URL = AWS_CLI_GIT_URL
    GIT_COMMIT = AWS_CLI_GIT_COMMIT
    PACKAGE_AUTHORITY = "conda-forge awscli 2.36.2"
    DOCUMENTATION_URL = "https://docs.aws.amazon.com/cli/latest/reference/s3/cp.html"
    EXPERIMENTAL = True

    @classmethod
    def common_input_types(cls) -> dict[str, Any]:
        return {
            "profile": ("STRING", {"default": "", "description": "Optional AWS CLI profile name"}),
            "region": ("STRING", {"default": "", "description": "Optional AWS region override"}),
            "anonymous": (
                "BOOLEAN",
                {
                    "default": False,
                    "description": "Access the bucket without credentials (adds --no-sign-request), e.g. open-data buckets like sg-nex-data",
                },
            ),
            "extra_args": (
                "STRING",
                {
                    "default": "",
                    "advanced": True,
                    "description": "Additional aws s3 cp arguments parsed with POSIX shell quoting",
                },
            ),
        }

    @classmethod
    def append_common_args(cls, command: list[str], inputs: dict[str, Any]) -> list[str]:
        profile = str(inputs.get("profile", "") or "").strip()
        region = str(inputs.get("region", "") or "").strip()
        if profile:
            command.extend(["--profile", profile])
        if region:
            command.extend(["--region", region])
        if cls._truthy(inputs.get("anonymous")):
            command.append("--no-sign-request")
        command.extend(extra_args(inputs.get("extra_args", "")))
        return command

    @classmethod
    def validate_common(cls, inputs: dict[str, Any]) -> bool | str:
        bucket_validation = validate_bucket(inputs.get("bucket"))
        if bucket_validation is not True:
            return bucket_validation
        for field in ("profile", "region"):
            refusal = value_from_file_refusal(cls.DISPLAY_NAME, field, str(inputs.get(field, "") or "").strip())
            if refusal is not None:
                return refusal
        try:
            parsed_extra_args = extra_args(inputs.get("extra_args", ""))
        except ValueError as exc:
            return f"{cls.DISPLAY_NAME} extra_args are invalid: {exc}"
        disallowed = sorted(
            {
                token.split("=", 1)[0].lower()
                for token in parsed_extra_args
                if may_name(token.split("=", 1)[0].lower(), DISALLOWED_S3_CP_OPTIONS)
            }
        )
        if disallowed:
            return (
                f"{cls.DISPLAY_NAME} extra_args may not use {', '.join(disallowed)}; "
                "the node contract requires one real object transfer"
            )
        return extra_args_refusal(cls.DISPLAY_NAME, parsed_extra_args) or True
