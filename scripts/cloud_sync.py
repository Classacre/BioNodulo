#!/usr/bin/env python3
"""Release one green application commit to the cloud (.github/workflows/cloud-sync.yml).

The workflow checks out this repository as BioNodulo/ and the website as
bionodulo-website/ side by side and runs these subcommands from the folder
that holds both, in this order:

    preflight        every secret and repository variable the release needs is set
    prepare-release  the commits are the exact, current and green ones; the site
                     version is bumped in a local website commit when needed
    check-access     the AWS, ECR, Lambda and OCIR credentials work (read-only)
    release-images   bionodulo-website/infrastructure/deploy-backend.sh all builds,
                     pushes and rolls out both images and records the release in
                     app-release.json, which is committed locally
    deploy           the heads have not moved; push the release commit to website
                     master, which is what makes Vercel build the new release

check-ci <sha> is also a command of its own: it answers whether the required
CI jobs of an application commit passed.

Nothing reaches the website before deploy, and deploy pushes a commit that
carries app-release.json: the release manifest, not deployment variables, is
what the website reads once a release is recorded, so the push is the switch.

Commands run through a Runner, which tests replace with a fake. Standard
library only, and Python 3.10 compatible: it runs on the system Python of the
GitHub runner, before anything is installed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

APP_DIR = Path("BioNodulo")
WEB_DIR = Path("bionodulo-website")
MANIFEST = Path("packages/types/release/app-release.json")
CATALOG_LOCK = Path("bionodulo/nodes/generated/catalog.lock.json")
SITE_PACKAGE = Path("apps/web/package.json")
APP_PACKAGE = Path("web/package.json")

# The one required check of the application CI (the "CI gate" job of ci.yml
# needs every other job and fails unless all of them succeeded).
REQUIRED_CI_JOBS = ("CI gate",)

# The secrets and repository variables the release cannot run without. The
# workflow maps each to an environment variable of the same name.
REQUIRED_SECRETS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "WEBSITE_REPO_PAT", "OCIR_TOKEN", "OCIR_USER")
REQUIRED_VARIABLES = ("WEBSITE_REPO", "OCIR_REGISTRY", "OCIR_NAMESPACE")

# AWS resources the release uses; infrastructure/deploy-backend.sh of the
# website names the same ones.
AWS_REGION = "us-east-1"
ECR_REPOSITORIES = ("bionodulo/editor-lambda", "bionodulo/worker")
EDITOR_FUNCTION = "bionodulo-production-editor"
PUBLIC_REGISTRY = "public.ecr.aws"

BOT_NAME = "bionodulo-cloud-sync[bot]"
BOT_EMAIL = "cloud-sync@bionodulo.com"

SHA = re.compile(r"[0-9a-f]{40}")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
CATALOG_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
ECR_IMAGE = re.compile(r"[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9._/-]+@(sha256:[0-9a-f]{64})")
IMAGE_BY_DIGEST = re.compile(r"[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}")
IMAGE_TAG = re.compile(r"Image tag: (rem-[0-9a-f]{8}-[0-9a-f]{8}-[0-9]{8})\b")


class ReleaseError(Exception):
    """A release check failed; the message says which, and nothing was changed after it."""


class CommandFailed(Exception):
    def __init__(self, program: str, returncode: int):
        super().__init__(f"{program} failed with exit code {returncode}")
        self.returncode = returncode


@dataclass
class Result:
    returncode: int
    stdout: bytes

    @property
    def text(self) -> str:
        return self.stdout.decode("utf-8", "replace")


class Runner:
    """Runs one external command without a shell; stderr goes to the job log.

    stdout is captured (with echo it is also copied to the log as it arrives).
    It is never part of an error, because some commands print sensitive data.
    """

    def __call__(
        self,
        args: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
        echo: bool = False,
    ) -> Result:
        environment = {**os.environ, **env} if env else None
        process = subprocess.Popen(
            list(args),
            cwd=cwd,
            env=environment,
            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
        )
        if stdin is not None:
            assert process.stdin is not None
            process.stdin.write(stdin.encode())
            process.stdin.close()
        assert process.stdout is not None
        chunks = []
        for chunk in iter(process.stdout.readline, b""):
            chunks.append(chunk)
            if echo:
                sys.stdout.buffer.write(chunk)
                sys.stdout.flush()
        return Result(process.wait(), b"".join(chunks))


RunnerType = Callable[..., Result]


def check(runner: RunnerType, args: Sequence[str], **options: object) -> Result:
    result = runner(args, **options)
    if result.returncode != 0:
        # Name the program and its subcommand only: later arguments can be
        # long or name private resources.
        words = [args[0], *args[3:]] if args[:2] == ["git", "-C"] else list(args)
        raise CommandFailed(" ".join(words[:2]), result.returncode)
    return result


def _git(runner: RunnerType, repo: Path, *args: str, **options: object) -> str:
    return check(runner, ["git", "-C", repo.as_posix(), *args], **options).text.strip()


def _head(runner: RunnerType, repo: Path) -> str:
    return _git(runner, repo, "rev-parse", "HEAD")


def _remote_head(runner: RunnerType, url_or_remote: str, ref: str, repo: Path | None = None) -> str:
    prefix = ["git"] if repo is None else ["git", "-C", repo.as_posix()]
    line = check(runner, [*prefix, "ls-remote", url_or_remote, ref]).text.strip()
    return line.split("\t", 1)[0] if line else ""


def _app_main(runner: RunnerType, repository: str) -> str:
    return _remote_head(runner, f"https://github.com/{repository}.git", "refs/heads/main")


def _website_master(runner: RunnerType, workspace: Path) -> str:
    return _remote_head(runner, "origin", "refs/heads/master", workspace / WEB_DIR)


def _gh(runner: RunnerType, path: str, *extra: str) -> list[dict]:
    """The JSON pages of a GitHub API read (--paginate prints one document per page)."""
    text = check(runner, ["gh", "api", path, *extra]).text
    decoder, pages, index = json.JSONDecoder(), [], 0
    while True:
        while index < len(text) and text[index].isspace():
            index += 1
        if index == len(text):
            break
        try:
            page, index = decoder.raw_decode(text, index)
        except ValueError:
            raise ReleaseError("GitHub returned an unexpected response") from None
        if not isinstance(page, dict):
            raise ReleaseError("GitHub returned an unexpected response")
        pages.append(page)
    return pages


def _rows(pages: list[dict], key: str) -> list[dict]:
    rows = [row for page in pages for row in page.get(key) or []]
    if not all(isinstance(row, dict) for row in rows):
        raise ReleaseError("GitHub returned an unexpected response")
    return rows


def _version(package: Path) -> str:
    return json.loads(package.read_text(encoding="utf-8"))["version"]


def _require_sha(value: str, message: str) -> str:
    if not SHA.fullmatch(value or ""):
        raise ReleaseError(message)
    return value


def _require_env(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise ReleaseError(f"Environment variable {name} is not set")
    return value


def _configure_bot(runner: RunnerType, repo: Path) -> None:
    _git(runner, repo, "config", "user.name", BOT_NAME)
    _git(runner, repo, "config", "user.email", BOT_EMAIL)


# ---- preflight ------------------------------------------------------------------


def preflight(env: Mapping[str, str]) -> None:
    """Refuse to start without every secret and variable; there are no fallbacks."""
    if env.get("PREPARED_ONLY") == "true" and not env.get("WEBSITE_REF"):
        raise ReleaseError("Prepared website ref required for this release")
    for name in REQUIRED_SECRETS:
        if not env.get(name):
            raise ReleaseError(f"Required production secret {name} is missing")
    for name in REQUIRED_VARIABLES:
        if not env.get(name):
            raise ReleaseError(f"Repository variable {name} is not set")
    if not REPOSITORY.fullmatch(env["WEBSITE_REPO"]):
        raise ReleaseError("Repository variable WEBSITE_REPO must name a repository as owner/name")


# ---- check-ci -------------------------------------------------------------------


def ci_passed(runner: RunnerType, repository: str, sha: str) -> bool:
    """True when a push run of ci.yml on main for this commit passed every required job.

    Reading the jobs rather than the run's conclusion lets a failed cloud-sync
    job (part of the same run) be repaired by hand without its own failure
    counting as a red build.
    """
    _require_sha(sha, "check-ci needs a full 40-character commit SHA")
    runs = _rows(
        _gh(runner, f"repos/{repository}/actions/workflows/ci.yml/runs?head_sha={sha}&branch=main&per_page=30"),
        "workflow_runs",
    )
    for ci_run in runs:
        if ci_run.get("event") != "push" or ci_run.get("head_sha") != sha:
            continue
        run_id = ci_run.get("id")
        if not isinstance(run_id, int) or isinstance(run_id, bool):
            raise ReleaseError("GitHub returned an invalid workflow run id")
        jobs = _rows(_gh(runner, f"repos/{repository}/actions/runs/{run_id}/jobs?per_page=100", "--paginate"), "jobs")
        conclusions = {job.get("name"): job.get("conclusion") for job in jobs}
        if all(conclusions.get(name) == "success" for name in REQUIRED_CI_JOBS):
            return True
    return False


# ---- prepare-release ------------------------------------------------------------


def prepare_release(
    runner: RunnerType,
    workspace: Path,
    *,
    repository: str,
    website_repo: str,
    event_name: str,
    app_ref: str,
    website_ref: str,
) -> dict[str, str]:
    """Admit only immutable, current, green sources; return the step outputs."""
    app, web = workspace / APP_DIR, workspace / WEB_DIR
    app_sha = _head(runner, app)
    web_sha = _head(runner, web)
    if not SHA.fullmatch(app_sha) or app_sha != _app_main(runner, repository):
        raise ReleaseError("App commit is no longer main HEAD; refusing stale release")
    if event_name == "workflow_dispatch":
        if not (SHA.fullmatch(app_ref) and SHA.fullmatch(website_ref)):
            raise ReleaseError("Manual release requires two full commit SHAs")
        if app_sha != app_ref:
            raise ReleaseError("The checked-out app commit is not the requested one")
        if not ci_passed(runner, repository, app_sha):
            raise ReleaseError("Required app CI jobs did not pass for this SHA")

    validated_master = ""
    if website_ref:
        if not SHA.fullmatch(website_ref) or web_sha != website_ref:
            raise ReleaseError("Prepared website ref must resolve to the supplied full SHA")
        website_runs = _rows(
            _gh(runner, f"repos/{website_repo}/actions/workflows/ci.yml/runs?head_sha={web_sha}&per_page=30"),
            "workflow_runs",
        )
        if not any(
            row.get("event") == "push" and row.get("conclusion") == "success" and row.get("head_sha") == web_sha
            for row in website_runs
        ):
            raise ReleaseError("No successful website CI run for prepared SHA")
        _git(runner, web, "fetch", "origin", "master")
        validated_master = _git(runner, web, "rev-parse", "origin/master")
        if web_sha != validated_master:
            is_ancestor = ["git", "-C", web.as_posix(), "merge-base", "--is-ancestor"]
            if runner([*is_ancestor, web_sha, validated_master]).returncode == 0:
                # The usual cause is a prepared ref left set after its release.
                raise ReleaseError(
                    "Website master already contains this prepared ref and is ahead of it (every release adds a commit"
                    " to master); clear CLOUD_SYNC_WEBSITE_REF or set it to a newer green website commit"
                )
            if runner([*is_ancestor, validated_master, web_sha]).returncode != 0:
                raise ReleaseError("Prepared website SHA must be at or ahead of current master")

    version = _version(app / APP_PACKAGE)
    site = _version(web / SITE_PACKAGE)
    master_sha = _website_master(runner, workspace)
    if not SHA.fullmatch(master_sha):
        raise ReleaseError("Could not read the website master commit")
    if website_ref and master_sha != validated_master:
        raise ReleaseError("Website master moved during prepared source validation")
    lock = json.loads((app / CATALOG_LOCK).read_text(encoding="utf-8"))
    digest = lock.get("catalog_digest") if isinstance(lock, dict) else None
    if not isinstance(digest, str) or not CATALOG_DIGEST.fullmatch(digest):
        raise ReleaseError("catalog.lock.json holds no valid catalog_digest")

    outputs = {"app_sha": app_sha, "version": version, "site": site, "master_sha": master_sha, "catalog_digest": digest}
    if website_ref:
        if site != version:
            raise ReleaseError("Prepared site and app versions differ")
        outputs["web_sha"] = web_sha
    elif site == version:
        print(f"Website master already declares {version}; use manual prepared refs to repin it.")
        outputs["current"] = "true"
    else:
        outputs["web_sha"] = _bump_site_version(runner, web, version, app_sha)
    return outputs


def _bump_site_version(runner: RunnerType, web: Path, version: str, app_sha: str) -> str:
    """Commit the site version locally; it is pushed last, with the release."""
    package_path = web / SITE_PACKAGE
    package = json.loads(package_path.read_text(encoding="utf-8"))
    package["version"] = version
    with open(package_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(package, indent=2, ensure_ascii=False) + "\n")
    _configure_bot(runner, web)
    _git(runner, web, "add", SITE_PACKAGE.as_posix())
    _git(runner, web, "commit", "-m", f"Site version {version}; editor pin {app_sha}")
    return _head(runner, web)


# ---- check-access ---------------------------------------------------------------


def check_access(runner: RunnerType, env: Mapping[str, str]) -> None:
    """Prove every production credential works before anything is built."""
    account = check(
        runner, ["aws", "sts", "get-caller-identity", "--query", "Account", "--output", "text"]
    ).text.strip()
    if not re.fullmatch(r"[0-9]{12}", account):
        raise ReleaseError("AWS credentials did not resolve to an account")
    check(
        runner, ["aws", "ecr", "describe-repositories", "--repository-names", *ECR_REPOSITORIES, "--region", AWS_REGION]
    )
    check(runner, ["aws", "lambda", "get-function", "--function-name", EDITOR_FUNCTION, "--region", AWS_REGION])
    # An isolated Docker config keeps these logins out of the runner's default
    # config; deploy-backend.sh logs in again for the real pushes.
    with tempfile.TemporaryDirectory() as docker_config:
        isolated = {"DOCKER_CONFIG": docker_config}
        password = check(runner, ["aws", "ecr", "get-login-password", "--region", AWS_REGION]).text
        check(
            runner,
            [
                "docker",
                "login",
                "--username",
                "AWS",
                "--password-stdin",
                f"{account}.dkr.ecr.{AWS_REGION}.amazonaws.com",
            ],
            stdin=password,
            env=isolated,
        )
        check(
            runner,
            ["docker", "login", _require_env(env, "OCIR_REGISTRY"), "--username", _require_env(env, "OCIR_USER")]
            + ["--password-stdin"],
            stdin=_require_env(env, "OCIR_TOKEN"),
            env=isolated,
        )
    print("Production service access verified")


# ---- release-images -------------------------------------------------------------


def release_images(
    runner: RunnerType,
    workspace: Path,
    *,
    app_sha: str,
    website_sha: str,
    catalog_digest: str,
    ocir_registry: str,
    ocir_namespace: str,
) -> dict[str, str]:
    """Build, push and roll out both images, then commit the recorded release locally.

    deploy-backend.sh moves the release pin only with target all and
    ALLOW_PIN_UPDATE=1 once app-release.json names a commit, so that is how it
    is called, once, for every release.
    """
    app, web = workspace / APP_DIR, workspace / WEB_DIR
    if _head(runner, app) != app_sha or _head(runner, web) != website_sha:
        raise ReleaseError("The checkouts are not at the admitted commits")
    try:
        # Anonymous pulls of the Lambda base images from the public registry
        # hit rate limits on shared runners. The password stays on stdin.
        password = check(runner, ["aws", "ecr-public", "get-login-password", "--region", AWS_REGION]).text
        check(runner, ["docker", "login", "--username", "AWS", "--password-stdin", PUBLIC_REGISTRY], stdin=password)
        output = check(
            runner, ["./deploy-backend.sh", "all"], cwd=web / "infrastructure", env={"ALLOW_PIN_UPDATE": "1"}, echo=True
        ).text
        manifest = json.loads((web / MANIFEST).read_text(encoding="utf-8"))
        worker_ref, oci_ref, digest = _recorded_worker(
            manifest,
            app_sha=app_sha,
            website_sha=website_sha,
            catalog_digest=catalog_digest,
            oci_prefix=f"{ocir_registry}/{ocir_namespace}/",
        )
        tags = set(IMAGE_TAG.findall(output))
        if len(tags) != 1 or not next(iter(tags)).startswith(f"rem-{app_sha[:8]}-{website_sha[:8]}-"):
            raise ReleaseError("deploy-backend.sh did not report the image tag of these commits")
        # The mirror is checked by its tag, so a tag pointing at another image
        # fails here even though the recorded digest exists in the registry.
        mirror_tag = f"{oci_ref.split('@', 1)[0]}:{tags.pop()}"
        raw = check(runner, ["docker", "buildx", "imagetools", "inspect", "--raw", mirror_tag]).stdout
        if "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
            raise ReleaseError("OCIR mirror digest differs from ECR")
    finally:
        runner(["docker", "logout", PUBLIC_REGISTRY])

    if runner(["git", "-C", web.as_posix(), "diff", "--quiet", "--", MANIFEST.as_posix()]).returncode == 0:
        raise ReleaseError("deploy-backend.sh did not record the release in app-release.json")
    _configure_bot(runner, web)
    _git(runner, web, "add", MANIFEST.as_posix())
    _git(runner, web, "commit", "-m", f"Release application {app_sha[:8]}")
    return {"worker_ref": worker_ref, "oci_ref": oci_ref, "release_sha": _head(runner, web)}


def _recorded_worker(
    manifest: object, *, app_sha: str, website_sha: str, catalog_digest: str, oci_prefix: str
) -> tuple[str, str, str]:
    """The manifest must describe exactly this release; return its worker image refs and digest."""
    if not isinstance(manifest, dict):
        raise ReleaseError("app-release.json is not a JSON object")
    if manifest.get("appCommit") != app_sha:
        raise ReleaseError("app-release.json does not record the released app commit")
    if manifest.get("workerWebsiteCommit") != website_sha:
        raise ReleaseError("app-release.json does not record the website commit the worker was built from")
    if manifest.get("catalogDigest") != catalog_digest:
        raise ReleaseError("app-release.json records another catalog digest")
    worker_ref = manifest.get("workerImage")
    oci_ref = manifest.get("workerImageOci")
    match = ECR_IMAGE.fullmatch(worker_ref) if isinstance(worker_ref, str) else None
    if match is None:
        raise ReleaseError("app-release.json records no ECR worker image pinned by digest")
    digest = match.group(1)
    if (
        not isinstance(oci_ref, str)
        or not oci_ref.startswith(oci_prefix)
        or not oci_ref.endswith("@" + digest)
        or not re.fullmatch(r"[a-z0-9._/-]+", oci_ref[len(oci_prefix) : -len(digest) - 1])
    ):
        raise ReleaseError("app-release.json records no OCIR mirror of the same worker image")
    editor_ref = manifest.get("editorImage")
    if not isinstance(editor_ref, str) or not IMAGE_BY_DIGEST.fullmatch(editor_ref):
        raise ReleaseError("app-release.json records no editor image pinned by digest")
    return worker_ref, oci_ref, digest


# ---- deploy ---------------------------------------------------------------------


def deploy(
    runner: RunnerType, workspace: Path, *, repository: str, app_sha: str, release_sha: str, expected_master: str
) -> None:
    """Push the release commit to website master if nothing moved since it was admitted."""
    web = workspace / WEB_DIR
    if _head(runner, web) != release_sha:
        raise ReleaseError("The website checkout is not at the release commit")
    if _app_main(runner, repository) != app_sha:
        raise ReleaseError("App main moved before the website deployment")
    if _website_master(runner, workspace) != expected_master:
        raise ReleaseError("Website master moved before the website deployment")
    if (
        runner(["git", "-C", web.as_posix(), "merge-base", "--is-ancestor", expected_master, release_sha]).returncode
        != 0
    ):
        raise ReleaseError("The release commit does not build on website master")
    _git(runner, web, "push", "origin", "HEAD:master")


# ---- command line ---------------------------------------------------------------


def _write_outputs(env: Mapping[str, str], outputs: Mapping[str, str]) -> None:
    path = env.get("GITHUB_OUTPUT")
    lines = "".join(f"{key}={value}\n" for key, value in outputs.items())
    if path:
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(lines)
    else:
        sys.stdout.write(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("preflight", help="require every release secret and repository variable")
    ci = commands.add_parser("check-ci", help="exit 0 when the required CI jobs passed for an app commit")
    ci.add_argument("sha")
    prepare = commands.add_parser("prepare-release", help="validate the release sources and bump the site version")
    prepare.add_argument("--app-ref", default="")
    prepare.add_argument("--website-ref", default="")
    commands.add_parser("check-access", help="verify the production credentials without changing anything")
    images = commands.add_parser("release-images", help="build, push and record the release images")
    images.add_argument("--app-sha", required=True)
    images.add_argument("--website-sha", required=True)
    images.add_argument("--catalog-digest", required=True)
    push = commands.add_parser("deploy", help="push the release commit to website master")
    push.add_argument("--app-sha", required=True)
    push.add_argument("--release-sha", required=True)
    push.add_argument("--expected-master", required=True)
    return parser


def run(argv: Sequence[str], env: Mapping[str, str], runner: RunnerType, workspace: Path) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "preflight":
        preflight(env)
    elif args.command == "check-ci":
        if not ci_passed(runner, _require_env(env, "GITHUB_REPOSITORY"), args.sha):
            raise ReleaseError("Required app CI jobs did not pass for this SHA")
    elif args.command == "prepare-release":
        _write_outputs(
            env,
            prepare_release(
                runner,
                workspace,
                repository=_require_env(env, "GITHUB_REPOSITORY"),
                website_repo=_require_env(env, "WEBSITE_REPO"),
                event_name=env.get("GITHUB_EVENT_NAME", ""),
                app_ref=args.app_ref,
                website_ref=args.website_ref,
            ),
        )
    elif args.command == "check-access":
        check_access(runner, env)
    elif args.command == "release-images":
        _write_outputs(
            env,
            release_images(
                runner,
                workspace,
                app_sha=_require_sha(args.app_sha, "release-images needs the full app commit SHA"),
                website_sha=_require_sha(args.website_sha, "release-images needs the full website commit SHA"),
                catalog_digest=args.catalog_digest,
                ocir_registry=_require_env(env, "OCIR_REGISTRY"),
                ocir_namespace=_require_env(env, "OCIR_NAMESPACE"),
            ),
        )
    elif args.command == "deploy":
        deploy(
            runner,
            workspace,
            repository=_require_env(env, "GITHUB_REPOSITORY"),
            app_sha=_require_sha(args.app_sha, "deploy needs the full app commit SHA"),
            release_sha=_require_sha(args.release_sha, "deploy needs the full release commit SHA"),
            expected_master=_require_sha(args.expected_master, "deploy needs the full website master SHA"),
        )
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    runner: RunnerType | None = None,
    workspace: Path | None = None,
) -> int:
    try:
        return run(
            sys.argv[1:] if argv is None else argv,
            os.environ if env is None else env,
            runner or Runner(),
            workspace or Path.cwd(),
        )
    except ReleaseError as error:
        print(str(error), file=sys.stderr)
        return 1
    except CommandFailed as error:
        print(str(error), file=sys.stderr)
        return error.returncode


if __name__ == "__main__":
    raise SystemExit(main())
