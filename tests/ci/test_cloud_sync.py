"""The cloud release commands (scripts/cloud_sync.py) behind .github/workflows/cloud-sync.yml.

External programs (gh, aws, docker, the website's deploy-backend.sh) are
replaced by a fake runner that keeps an event log, so each test states which
side effects a release may have and in what order. The last tests run the
whole release against real git repositories, with only the cloud faked.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from scripts import cloud_sync as cs

APP = "a" * 40
WEB = "b" * 40
MASTER = "c" * 40
OLD_APP = "e" * 40
REPO = "owner/app"
WEBSITE_REPO = "owner/website"
CATALOG = "sha256:" + "d" * 64
ACCOUNT = "123456789012"
PUBLIC_PASSWORD = "fixture-public-registry-password-never-log"
ECR_PASSWORD = "fixture-ecr-password-never-log"
OCIR_PASSWORD = "fixture-ocir-password-never-log"
OCIR_REGISTRY = "registry.example"
OCIR_NAMESPACE = "tenancy"
MIRROR_MANIFEST = b'{"schemaVersion":2,"fixture":"exact-oci-manifest"}'
WORKER_DIGEST = "sha256:" + hashlib.sha256(MIRROR_MANIFEST).hexdigest()
ECR_WORKER = f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/bionodulo/worker@{WORKER_DIGEST}"
OCI_WORKER = f"{OCIR_REGISTRY}/{OCIR_NAMESPACE}/bionodulo-worker@{WORKER_DIGEST}"
EDITOR = f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/bionodulo/editor-lambda@sha256:" + "f" * 64
SECRETS = (PUBLIC_PASSWORD, ECR_PASSWORD, OCIR_PASSWORD)


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def _make_workspace(root: Path, *, app_version: str = "0.2.0", site_version: str = "0.2.0") -> Path:
    _write_json(root / cs.APP_DIR / cs.APP_PACKAGE, {"name": "bionodulo-web", "version": app_version})
    _write_json(root / cs.APP_DIR / cs.CATALOG_LOCK, {"schema": "v3", "catalog_digest": CATALOG})
    _write_json(
        root / cs.WEB_DIR / cs.SITE_PACKAGE,
        {"name": "@bionodulo/web", "version": site_version, "private": True, "scripts": {"build": "next build"}},
    )
    _write_json(
        root / cs.WEB_DIR / cs.MANIFEST,
        {
            "schema": 1,
            "appVersion": "0.1.0",
            "appCommit": OLD_APP,
            "catalogDigest": "sha256:" + "0" * 64,
            "contractSha256": "1" * 64,
            "workerImage": None,
            "workerImageOci": None,
            "workerWebsiteCommit": None,
            "editorImage": None,
        },
    )
    return root


class FakeRunner:
    """Answers the commands the release runs; records calls and side effects."""

    def __init__(self, workspace: Path, **state: object):
        self.workspace = workspace
        self.calls: list[dict] = []
        self.events: list[str] = []
        self.heads = {"app": APP, "web": WEB}
        self.main = APP
        self.master = MASTER
        self.fetched_master: str | None = None
        self.ancestor = True
        self.website_runs = [{"event": "push", "conclusion": "success", "head_sha": WEB}]
        self.ci_runs = [{"id": 7, "event": "push", "head_sha": APP}]
        self.ci_jobs = {
            7: [{"jobs": [{"name": "Python", "conclusion": "success"}, {"name": "CI gate", "conclusion": "success"}]}]
        }
        self.account = ACCOUNT
        self.public_auth_fails = False
        self.deploy_exit = 0
        self.deploy_records = True
        self.recorded: dict = {}
        self.image_tag_commits: tuple[str, str] | None = None
        self.mirror_manifest = MIRROR_MANIFEST
        self.manifest_text = (workspace / cs.WEB_DIR / cs.MANIFEST).read_text(encoding="utf-8")
        for key, value in state.items():
            setattr(self, key, value)

    # Which checkout a git -C path names.
    def _repo(self, path: str) -> str:
        return "app" if Path(path).name == cs.APP_DIR.name else "web"

    def head(self, repo: str) -> str:
        return self.heads[repo]

    def __call__(self, args, *, cwd=None, env=None, stdin=None, echo=False) -> cs.Result:
        args = list(args)
        self.calls.append({"args": args, "cwd": cwd, "env": dict(env or {}), "stdin": stdin})
        answer = self.respond(args, cwd, env or {}, stdin)
        code, out = answer if isinstance(answer, tuple) else (0, answer)
        return cs.Result(code, out if isinstance(out, bytes) else out.encode())

    def respond(self, args, cwd, env, stdin):
        program = args[0]
        if program == "git":
            return self.git(args[1:])
        if program == "gh":
            return self.gh(args[2], args[3:])
        if program == "aws":
            return self.aws(args[1:])
        if program == "docker":
            return self.docker(args[1:], env, stdin)
        if program == "./deploy-backend.sh":
            return self.deploy_backend(args[1:], cwd, env)
        raise AssertionError(f"unexpected command {args}")

    def git(self, args):
        if args[:2] == ["ls-remote", f"https://github.com/{REPO}.git"]:
            return f"{self.main}\trefs/heads/main\n"
        assert args[0] == "-C", args
        repo, command = self._repo(args[1]), args[2:]
        if command == ["rev-parse", "HEAD"]:
            return self.head(repo) + "\n"
        if command == ["ls-remote", "origin", "refs/heads/master"]:
            return f"{self.master}\trefs/heads/master\n"
        if command == ["fetch", "origin", "master"]:
            return ""
        if command == ["rev-parse", "origin/master"]:
            return (self.fetched_master or self.master) + "\n"
        if command[:2] == ["merge-base", "--is-ancestor"]:
            # ancestor: master is behind the checked-out website commit; else the two diverged.
            return (0 if self.ancestor and command[2] == (self.fetched_master or self.master) else 1), ""
        if command[0] == "config":
            return ""
        if command[0] == "add":
            self.events.append(f"add {command[1]}")
            return ""
        if command[:2] == ["commit", "-m"]:
            self.events.append(f"commit {command[2]}")
            self.heads[repo] = hashlib.sha1(command[2].encode()).hexdigest()
            return ""
        if command[:2] == ["diff", "--quiet"]:
            current = (self.workspace / cs.WEB_DIR / cs.MANIFEST).read_text(encoding="utf-8")
            return (0 if current == self.manifest_text else 1), ""
        if command == ["push", "origin", "HEAD:master"]:
            self.events.append("push")
            return ""
        raise AssertionError(f"unexpected git command {args}")

    def gh(self, path, extra):
        if path.startswith(f"repos/{REPO}/actions/workflows/ci.yml/runs?"):
            return json.dumps({"workflow_runs": self.ci_runs})
        if path.startswith(f"repos/{REPO}/actions/runs/"):
            assert extra == ["--paginate"]
            run_id = int(path.split("/")[5])
            return "".join(json.dumps(page) for page in self.ci_jobs.get(run_id, [{"jobs": []}]))
        if path.startswith(f"repos/{WEBSITE_REPO}/actions/workflows/ci.yml/runs?"):
            return json.dumps({"workflow_runs": self.website_runs})
        raise AssertionError(f"unexpected gh read {path}")

    def aws(self, args):
        if args[:2] == ["sts", "get-caller-identity"]:
            return self.account + "\n"
        if args[:2] in (["ecr", "describe-repositories"], ["lambda", "get-function"]):
            return '{"Configuration": {"Environment": {"Variables": {"PROXY": "never-print"}}}}'
        if args[:2] == ["ecr", "get-login-password"]:
            return ECR_PASSWORD
        if args[:2] == ["ecr-public", "get-login-password"]:
            self.events.append("public-auth")
            return (23, "") if self.public_auth_fails else PUBLIC_PASSWORD
        raise AssertionError(f"unexpected aws command {args}")

    def docker(self, args, env, stdin):
        if args == ["login", "--username", "AWS", "--password-stdin", "public.ecr.aws"]:
            assert stdin == PUBLIC_PASSWORD
            self.events.append("public-login")
            return ""
        if args[0] == "login":
            self.events.append(f"login {args[-1] if args[-1] != '--password-stdin' else args[1]}")
            return "Login Succeeded"
        if args == ["logout", "public.ecr.aws"]:
            self.events.append("public-logout")
            return ""
        if args[:4] == ["buildx", "imagetools", "inspect", "--raw"]:
            self.events.append(f"mirror-inspect {args[4]}")
            return self.mirror_manifest
        raise AssertionError(f"unexpected docker command {args}")

    def deploy_backend(self, args, cwd, env):
        """Mirrors the pin rule of deploy-backend.sh: a recorded commit moves only with all + ALLOW_PIN_UPDATE."""
        assert Path(cwd) == self.workspace / cs.WEB_DIR / "infrastructure"
        self.events.append(f"deploy {' '.join(args)} ALLOW_PIN_UPDATE={env.get('ALLOW_PIN_UPDATE')}")
        manifest_path = self.workspace / cs.WEB_DIR / cs.MANIFEST
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        app_sha, web_sha = self.head("app"), self.head("web")
        if manifest["appCommit"] not in (None, app_sha) and (env.get("ALLOW_PIN_UPDATE") != "1" or args != ["all"]):
            return 1, f"[error] app-release.json pins application commit {manifest['appCommit']}\n"
        if self.deploy_exit:
            return self.deploy_exit, ""
        tag_app, tag_web = self.image_tag_commits or (app_sha, web_sha)
        if self.deploy_records:
            manifest.update(
                appCommit=app_sha,
                appVersion="0.2.0",
                catalogDigest=CATALOG,
                workerImage=ECR_WORKER,
                workerImageOci=OCI_WORKER,
                workerWebsiteCommit=web_sha,
                editorImage=EDITOR,
            )
            manifest.update(self.recorded)
            _write_json(manifest_path, manifest)
        return f"\x1b[1;36m[deploy]\x1b[0m Image tag: rem-{tag_app[:8]}-{tag_web[:8]}-20261218 (app {tag_app[:8]})\n"


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return _make_workspace(tmp_path)


def _prepare(fake: FakeRunner, *, event: str = "push", app_ref: str = "", website_ref: str = WEB) -> dict:
    return cs.prepare_release(
        fake,
        fake.workspace,
        repository=REPO,
        website_repo=WEBSITE_REPO,
        event_name=event,
        app_ref=app_ref,
        website_ref=website_ref,
    )


def _release(fake: FakeRunner, **changes: str) -> dict:
    options = {"app_sha": APP, "website_sha": WEB, "catalog_digest": CATALOG}
    options.update(changes)
    return cs.release_images(
        fake, fake.workspace, ocir_registry=OCIR_REGISTRY, ocir_namespace=OCIR_NAMESPACE, **options
    )


def _mutations(fake: FakeRunner) -> list[str]:
    return [event for event in fake.events if event.startswith(("commit", "push", "deploy", "public-login"))]


# ---- preflight --------------------------------------------------------------------

COMPLETE_ENV = {
    **{name: f"value-of-{name.lower()}" for name in cs.REQUIRED_SECRETS},
    "WEBSITE_REPO": WEBSITE_REPO,
    "OCIR_REGISTRY": OCIR_REGISTRY,
    "OCIR_NAMESPACE": OCIR_NAMESPACE,
}


def test_preflight_accepts_a_complete_configuration() -> None:
    cs.preflight(COMPLETE_ENV)


@pytest.mark.parametrize("name", cs.REQUIRED_SECRETS + cs.REQUIRED_VARIABLES)
def test_preflight_refuses_any_missing_secret_or_variable(name: str) -> None:
    with pytest.raises(cs.ReleaseError, match=name):
        cs.preflight({**COMPLETE_ENV, name: ""})


def test_a_prepared_only_release_needs_the_prepared_ref() -> None:
    with pytest.raises(cs.ReleaseError, match="Prepared website ref required"):
        cs.preflight({**COMPLETE_ENV, "PREPARED_ONLY": "true"})
    cs.preflight({**COMPLETE_ENV, "PREPARED_ONLY": "true", "WEBSITE_REF": WEB})


def test_preflight_refuses_a_website_repo_that_is_not_owner_and_name() -> None:
    with pytest.raises(cs.ReleaseError, match="owner/name"):
        cs.preflight({**COMPLETE_ENV, "WEBSITE_REPO": "https://example.com/owner/website"})


def test_the_workflow_sets_every_value_preflight_requires() -> None:
    import yaml

    workflow = yaml.safe_load((Path(cs.__file__).parents[1] / ".github/workflows/cloud-sync.yml").read_text("utf-8"))
    step = next(s for s in workflow["jobs"]["sync"]["steps"] if "preflight" in s.get("run", ""))
    provided = set(workflow["env"]) | set(step["env"])
    assert set(cs.REQUIRED_SECRETS + cs.REQUIRED_VARIABLES) <= provided


# ---- check-ci ---------------------------------------------------------------------


def test_a_passed_ci_gate_is_green(workspace: Path) -> None:
    assert cs.ci_passed(FakeRunner(workspace), REPO, APP)


@pytest.mark.parametrize("conclusion", ["failure", "skipped", "cancelled", None])
def test_a_ci_gate_that_did_not_pass_is_red(workspace: Path, conclusion: str | None) -> None:
    fake = FakeRunner(workspace, ci_jobs={7: [{"jobs": [{"name": "CI gate", "conclusion": conclusion}]}]})
    assert not cs.ci_passed(fake, REPO, APP)


def test_other_jobs_passing_without_the_gate_is_red(workspace: Path) -> None:
    fake = FakeRunner(workspace, ci_jobs={7: [{"jobs": [{"name": "Python", "conclusion": "success"}]}]})
    assert not cs.ci_passed(fake, REPO, APP)


def test_only_push_runs_of_that_commit_count(workspace: Path) -> None:
    runs = [{"id": 7, "event": "pull_request", "head_sha": APP}, {"id": 8, "event": "push", "head_sha": "9" * 40}]
    gate = [{"jobs": [{"name": "CI gate", "conclusion": "success"}]}]
    assert not cs.ci_passed(FakeRunner(workspace, ci_runs=runs, ci_jobs={7: gate, 8: gate}), REPO, APP)


def test_a_rerun_or_a_later_page_can_carry_the_green_gate(workspace: Path) -> None:
    runs = [{"id": 7, "event": "push", "head_sha": APP}, {"id": 9, "event": "push", "head_sha": APP}]
    pages = [
        {"jobs": [{"name": "Python", "conclusion": "success"}]},
        {"jobs": [{"name": "CI gate", "conclusion": "success"}]},
    ]
    jobs = {7: [{"jobs": [{"name": "CI gate", "conclusion": "failure"}]}], 9: pages}
    assert cs.ci_passed(FakeRunner(workspace, ci_runs=runs, ci_jobs=jobs), REPO, APP)


def test_check_ci_refuses_a_short_sha_before_asking_github(workspace: Path) -> None:
    fake = FakeRunner(workspace)
    with pytest.raises(cs.ReleaseError, match="full 40-character"):
        cs.ci_passed(fake, REPO, APP[:12])
    assert fake.calls == []


def test_check_ci_command_exit_codes(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    env = {"GITHUB_REPOSITORY": REPO}
    assert cs.main(["check-ci", APP], env=env, runner=FakeRunner(workspace), workspace=workspace) == 0
    red = FakeRunner(workspace, ci_jobs={7: [{"jobs": [{"name": "CI gate", "conclusion": "failure"}]}]})
    assert cs.main(["check-ci", APP], env=env, runner=red, workspace=workspace) == 1
    assert "Required app CI jobs did not pass" in capsys.readouterr().err


# ---- prepare-release --------------------------------------------------------------


def test_a_green_prepared_ref_ahead_of_master_is_admitted(workspace: Path) -> None:
    fake = FakeRunner(workspace)
    outputs = _prepare(fake)
    assert outputs == {
        "app_sha": APP,
        "version": "0.2.0",
        "site": "0.2.0",
        "master_sha": MASTER,
        "catalog_digest": CATALOG,
        "web_sha": WEB,
    }
    assert _mutations(fake) == []


def test_a_prepared_ref_equal_to_master_is_admitted_and_never_marked_current(workspace: Path) -> None:
    outputs = _prepare(FakeRunner(workspace, master=WEB))
    assert outputs["web_sha"] == WEB
    assert "current" not in outputs


def test_the_default_path_bumps_the_site_version_in_a_local_commit(tmp_path: Path) -> None:
    workspace = _make_workspace(tmp_path, app_version="0.3.0", site_version="0.2.0")
    fake = FakeRunner(workspace)
    outputs = _prepare(fake, website_ref="")
    package = workspace / cs.WEB_DIR / cs.SITE_PACKAGE
    assert json.loads(package.read_text(encoding="utf-8")) == {
        "name": "@bionodulo/web",
        "version": "0.3.0",
        "private": True,
        "scripts": {"build": "next build"},
    }
    assert b"\r\n" not in package.read_bytes()
    assert fake.events == [f"add {cs.SITE_PACKAGE.as_posix()}", f"commit Site version 0.3.0; editor pin {APP}"]
    assert outputs["web_sha"] == fake.heads["web"] != WEB
    assert "push" not in fake.events


def test_a_site_that_already_declares_the_version_is_current_and_left_alone(workspace: Path) -> None:
    fake = FakeRunner(workspace)
    outputs = _prepare(fake, website_ref="")
    assert outputs["current"] == "true"
    assert "web_sha" not in outputs
    assert fake.events == []


@pytest.mark.parametrize(
    ("website_ref", "state", "message"),
    [
        (WEB[:8], {}, "must resolve to the supplied full SHA"),
        ("9" * 40, {}, "must resolve to the supplied full SHA"),
        (WEB, {"website_runs": []}, "No successful website CI run"),
        (WEB, {"website_runs": [{"event": "push", "conclusion": "failure", "head_sha": WEB}]}, "No successful"),
        (WEB, {"website_runs": [{"event": "pull_request", "conclusion": "success", "head_sha": WEB}]}, "No successful"),
        (WEB, {"main": "9" * 40}, "no longer main HEAD"),
        (WEB, {"ancestor": False}, "at or ahead of current master"),
        (WEB, {"fetched_master": "9" * 40}, "master moved during prepared source validation"),
    ],
)
def test_prepared_sources_stay_fail_closed(workspace: Path, website_ref: str, state: dict, message: str) -> None:
    fake = FakeRunner(workspace, **state)
    with pytest.raises(cs.ReleaseError, match=message):
        _prepare(fake, website_ref=website_ref)
    assert _mutations(fake) == []


def test_a_prepared_site_with_another_version_is_refused(tmp_path: Path) -> None:
    fake = FakeRunner(_make_workspace(tmp_path, site_version="0.1.9"))
    with pytest.raises(cs.ReleaseError, match="Prepared site and app versions differ"):
        _prepare(fake)
    assert _mutations(fake) == []


def test_an_invalid_catalog_digest_is_refused(workspace: Path) -> None:
    _write_json(workspace / cs.APP_DIR / cs.CATALOG_LOCK, {"catalog_digest": "sha256:short"})
    with pytest.raises(cs.ReleaseError, match="catalog_digest"):
        _prepare(FakeRunner(workspace))


@pytest.mark.parametrize(
    ("app_ref", "website_ref", "message"),
    [("", WEB, "two full commit SHAs"), (APP, WEB[:7], "two full commit SHAs"), ("9" * 40, WEB, "not the requested")],
)
def test_a_manual_release_names_two_exact_commits(
    workspace: Path, app_ref: str, website_ref: str, message: str
) -> None:
    with pytest.raises(cs.ReleaseError, match=message):
        _prepare(FakeRunner(workspace), event="workflow_dispatch", app_ref=app_ref, website_ref=website_ref)


def test_a_manual_release_refuses_a_commit_whose_ci_did_not_pass(workspace: Path) -> None:
    red = FakeRunner(workspace, ci_jobs={7: [{"jobs": [{"name": "CI gate", "conclusion": "failure"}]}]})
    with pytest.raises(cs.ReleaseError, match="Required app CI jobs did not pass"):
        _prepare(red, event="workflow_dispatch", app_ref=APP)
    assert _prepare(FakeRunner(workspace), event="workflow_dispatch", app_ref=APP)["web_sha"] == WEB


def test_prepare_release_writes_github_outputs(workspace: Path, tmp_path: Path) -> None:
    output = tmp_path / "github_output"
    env = {
        "GITHUB_REPOSITORY": REPO,
        "WEBSITE_REPO": WEBSITE_REPO,
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_OUTPUT": str(output),
    }
    code = cs.main(
        ["prepare-release", "--website-ref", WEB], env=env, runner=FakeRunner(workspace), workspace=workspace
    )
    assert code == 0
    assert dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())["web_sha"] == WEB


# ---- check-access -----------------------------------------------------------------


def test_access_check_logs_in_with_an_isolated_docker_config(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeRunner(workspace)
    env = {**COMPLETE_ENV, "OCIR_USER": "tenancy/robot", "OCIR_TOKEN": OCIR_PASSWORD}
    assert cs.main(["check-access"], env=env, runner=fake, workspace=workspace) == 0
    logins = [call for call in fake.calls if call["args"][:2] == ["docker", "login"]]
    assert [call["args"][-1] for call in logins] == [f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com", "--password-stdin"]
    assert logins[1]["args"][2:5] == [OCIR_REGISTRY, "--username", "tenancy/robot"]
    assert [call["stdin"] for call in logins] == [ECR_PASSWORD, OCIR_PASSWORD]
    config = {call["env"]["DOCKER_CONFIG"] for call in logins}
    assert len(config) == 1 and not Path(config.pop()).exists()
    captured = capsys.readouterr()
    assert "never-print" not in captured.out + captured.err
    assert not any(secret in captured.out + captured.err for secret in SECRETS)


def test_an_unresolved_aws_account_stops_before_any_login(workspace: Path) -> None:
    fake = FakeRunner(workspace, account="None")
    with pytest.raises(cs.ReleaseError, match="account"):
        cs.check_access(fake, COMPLETE_ENV)
    assert not any(call["args"][:2] == ["docker", "login"] for call in fake.calls)


# ---- release-images ---------------------------------------------------------------


def test_the_release_authenticates_builds_checks_the_mirror_logs_out_and_records(workspace: Path) -> None:
    fake = FakeRunner(workspace)
    outputs = _release(fake)
    manifest = cs.MANIFEST.as_posix()
    assert fake.events == [
        "public-auth",
        "public-login",
        "deploy all ALLOW_PIN_UPDATE=1",
        f"mirror-inspect {OCIR_REGISTRY}/{OCIR_NAMESPACE}/bionodulo-worker:rem-{APP[:8]}-{WEB[:8]}-20261218",
        "public-logout",
        f"add {manifest}",
        f"commit Release application {APP[:8]}",
    ]
    assert outputs == {"worker_ref": ECR_WORKER, "oci_ref": OCI_WORKER, "release_sha": fake.heads["web"]}


def test_a_recorded_pin_of_another_commit_moves_with_one_all_deploy(workspace: Path) -> None:
    """After the first recorded release, editor and worker deploys alone would be refused."""
    fake = FakeRunner(workspace)
    assert json.loads(fake.manifest_text)["appCommit"] == OLD_APP
    _release(fake)
    deploys = [call for call in fake.calls if call["args"][0] == "./deploy-backend.sh"]
    assert [call["args"] for call in deploys] == [["./deploy-backend.sh", "all"]]
    assert deploys[0]["env"] == {"ALLOW_PIN_UPDATE": "1"}
    recorded = json.loads((workspace / cs.WEB_DIR / cs.MANIFEST).read_text(encoding="utf-8"))
    assert recorded["appCommit"] == APP and recorded["workerWebsiteCommit"] == WEB


def test_a_public_registry_auth_failure_stops_before_any_image_rollout(workspace: Path) -> None:
    fake = FakeRunner(workspace, public_auth_fails=True)
    with pytest.raises(cs.CommandFailed):
        _release(fake)
    assert fake.events == ["public-auth", "public-logout"]


def test_a_failed_build_still_logs_out_and_keeps_its_exit_code(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeRunner(workspace, deploy_exit=24)
    env = {"OCIR_REGISTRY": OCIR_REGISTRY, "OCIR_NAMESPACE": OCIR_NAMESPACE}
    argv = ["release-images", "--app-sha", APP, "--website-sha", WEB, "--catalog-digest", CATALOG]
    assert cs.main(argv, env=env, runner=fake, workspace=workspace) == 24
    assert fake.events == ["public-auth", "public-login", "deploy all ALLOW_PIN_UPDATE=1", "public-logout"]
    captured = capsys.readouterr()
    assert "./deploy-backend.sh all failed with exit code 24" in captured.err
    assert not any(secret in captured.out + captured.err for secret in SECRETS)


def test_checkouts_that_moved_stop_before_any_login(workspace: Path) -> None:
    fake = FakeRunner(workspace)
    with pytest.raises(cs.ReleaseError, match="admitted commits"):
        _release(fake, website_sha="9" * 40)
    assert fake.events == []


@pytest.mark.parametrize(
    ("state", "message"),
    [
        ({"deploy_records": False}, "app commit"),
        ({"recorded": {"appCommit": OLD_APP}}, "app commit"),
        ({"recorded": {"workerWebsiteCommit": MASTER}}, "website commit"),
        ({"recorded": {"catalogDigest": "sha256:" + "0" * 64}}, "catalog digest"),
        ({"recorded": {"workerImage": "registry.example/worker:latest"}}, "ECR worker image"),
        ({"recorded": {"workerImageOci": f"elsewhere.example/{OCIR_NAMESPACE}/worker@{WORKER_DIGEST}"}}, "OCIR mirror"),
        ({"recorded": {"workerImageOci": OCI_WORKER.replace(WORKER_DIGEST, "sha256:" + "0" * 64)}}, "OCIR mirror"),
        ({"recorded": {"editorImage": None}}, "editor image"),
        ({"recorded": {"editorImage": "registry.example/editor:latest"}}, "editor image"),
        ({"image_tag_commits": (OLD_APP, WEB)}, "image tag"),
        ({"mirror_manifest": b'{"another":"image"}'}, "OCIR mirror digest differs"),
    ],
)
def test_a_release_that_was_not_recorded_exactly_is_never_committed(workspace: Path, state: dict, message: str) -> None:
    fake = FakeRunner(workspace, **state)
    with pytest.raises(cs.ReleaseError, match=message):
        _release(fake)
    assert fake.events[-1] == "public-logout"
    assert not any(event.startswith(("add", "commit", "push")) for event in fake.events)


def test_an_unchanged_manifest_is_not_a_recorded_release(workspace: Path) -> None:
    # The first release records the manifest; the second writes the same bytes
    # again, as if it had rebuilt nothing new.
    fake = FakeRunner(workspace)
    _release(fake)
    fake.manifest_text = (workspace / cs.WEB_DIR / cs.MANIFEST).read_text(encoding="utf-8")
    fake.heads["web"] = WEB
    fake.events.clear()
    with pytest.raises(cs.ReleaseError, match="did not record the release"):
        _release(fake)
    assert not any(event.startswith(("add", "commit")) for event in fake.events)


# ---- deploy -----------------------------------------------------------------------

RELEASE = "4" * 40


def _deploy(fake: FakeRunner, **changes: str) -> None:
    options = {"repository": REPO, "app_sha": APP, "release_sha": RELEASE, "expected_master": MASTER}
    options.update(changes)
    cs.deploy(fake, fake.workspace, **options)


def test_a_failed_git_command_is_named_by_its_subcommand(workspace: Path) -> None:
    fake = FakeRunner(workspace)
    fake.git = lambda args: (128, "")
    with pytest.raises(cs.CommandFailed, match="^git rev-parse failed with exit code 128$"):
        _deploy(fake)


def test_deploy_pushes_the_release_commit_once(workspace: Path) -> None:
    fake = FakeRunner(workspace, heads={"app": APP, "web": RELEASE})
    _deploy(fake)
    assert fake.events == ["push"]


@pytest.mark.parametrize(
    ("state", "message"),
    [
        ({"main": "9" * 40}, "App main moved"),
        ({"master": "9" * 40}, "Website master moved"),
        ({"heads": {"app": APP, "web": WEB}}, "not at the release commit"),
        ({"ancestor": False}, "does not build on website master"),
    ],
)
def test_stale_heads_never_push(workspace: Path, state: dict, message: str) -> None:
    fake = FakeRunner(workspace, **{"heads": {"app": APP, "web": RELEASE}, **state})
    with pytest.raises(cs.ReleaseError, match=message):
        _deploy(fake)
    assert "push" not in fake.events


# ---- the whole release against real git -------------------------------------------


class RealGitRunner(FakeRunner):
    """Real git for the checkouts and the website remote; the cloud and GitHub stay fake."""

    def head(self, repo: str) -> str:
        folder = self.workspace / (cs.APP_DIR if repo == "app" else cs.WEB_DIR)
        return subprocess.run(
            ["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()

    def git(self, args):
        if args[:2] == ["ls-remote", f"https://github.com/{REPO}.git"]:
            return f"{self.head('app')}\trefs/heads/main\n"
        result = subprocess.run(["git", *args], capture_output=True)
        if args[2:3] == ["push"] and result.returncode == 0:
            self.events.append("push")
        if args[2:3] == ["commit"] and result.returncode == 0:
            self.events.append(f"commit {args[4]}")
        return result.returncode, result.stdout

    def gh(self, path, extra):
        self.ci_runs = [{"id": 7, "event": "push", "head_sha": self.head("app")}]
        self.website_runs = [{"event": "push", "conclusion": "success", "head_sha": self.head("web")}]
        return super().gh(path, extra)


def _git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def real_repos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # A developer's global git settings (signing, hooks, autocrlf) must not leak in.
    empty = tmp_path / "gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    workspace = _make_workspace(tmp_path / "work", app_version="0.3.0", site_version="0.2.0")
    identity = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]
    for folder in (workspace / cs.APP_DIR, tmp_path / "seed"):
        folder.mkdir(parents=True, exist_ok=True)
    seed = tmp_path / "seed"
    for relative in (cs.SITE_PACKAGE, cs.MANIFEST):
        (seed / relative).parent.mkdir(parents=True, exist_ok=True)
        (seed / relative).write_bytes((workspace / cs.WEB_DIR / relative).read_bytes())
    (seed / "infrastructure").mkdir()
    (seed / "infrastructure/README.md").write_text("deploy scripts\n", encoding="utf-8", newline="\n")
    _git("init", "-q", "-b", "master", cwd=seed)
    _git(*identity, "add", "-A", cwd=seed)
    _git(*identity, "commit", "-q", "-m", "website", cwd=seed)
    origin = tmp_path / "website.git"
    _git("clone", "-q", "--bare", str(seed), str(origin))
    (workspace / cs.WEB_DIR).rename(tmp_path / "unused-website")
    _git("clone", "-q", str(origin), str(workspace / cs.WEB_DIR))
    _git("init", "-q", "-b", "main", cwd=workspace / cs.APP_DIR)
    _git(*identity, "add", "-A", cwd=workspace / cs.APP_DIR)
    _git(*identity, "commit", "-q", "-m", "app", cwd=workspace / cs.APP_DIR)
    return workspace


def test_a_release_over_a_recorded_pin_pushes_the_manifest_with_the_bump(real_repos: Path, tmp_path: Path) -> None:
    workspace = real_repos
    fake = RealGitRunner(workspace)
    app_sha = fake.head("app")
    master_before = fake.head("web")
    output = tmp_path / "github_output"
    env = {
        "GITHUB_REPOSITORY": REPO,
        "WEBSITE_REPO": WEBSITE_REPO,
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_OUTPUT": str(output),
        "OCIR_REGISTRY": OCIR_REGISTRY,
        "OCIR_NAMESPACE": OCIR_NAMESPACE,
    }

    def step(*argv: str) -> dict:
        output.write_text("", encoding="utf-8")
        assert cs.main(list(argv), env=env, runner=fake, workspace=workspace) == 0
        return dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())

    rel = step("prepare-release", "--website-ref", "")
    images = step(
        "release-images",
        "--app-sha",
        rel["app_sha"],
        "--website-sha",
        rel["web_sha"],
        "--catalog-digest",
        rel["catalog_digest"],
    )
    step(
        "deploy",
        "--app-sha",
        rel["app_sha"],
        "--release-sha",
        images["release_sha"],
        "--expected-master",
        rel["master_sha"],
    )

    origin = tmp_path / "website.git"
    assert _git("rev-parse", "master", cwd=origin) == images["release_sha"]
    assert _git("rev-list", "--count", f"{master_before}..master", cwd=origin) == "2"
    assert _git("diff", "--name-only", f"{rel['web_sha']}..master", cwd=origin) == cs.MANIFEST.as_posix()
    pushed = json.loads(_git("show", f"master:{cs.MANIFEST.as_posix()}", cwd=origin))
    assert pushed["appCommit"] == app_sha != OLD_APP
    assert pushed["workerWebsiteCommit"] == rel["web_sha"]
    assert json.loads(_git("show", f"master:{cs.SITE_PACKAGE.as_posix()}", cwd=origin))["version"] == "0.3.0"
    assert (
        fake.events.index("deploy all ALLOW_PIN_UPDATE=1")
        < fake.events.index(f"commit Release application {app_sha[:8]}")
        < fake.events.index("push")
    )


def test_a_prepared_ref_serves_one_release(real_repos: Path, tmp_path: Path) -> None:
    """CLOUD_SYNC_WEBSITE_REF left set after its release stops the next push to app main, and says why."""
    workspace = real_repos
    app, web, origin = workspace / cs.APP_DIR, workspace / cs.WEB_DIR, tmp_path / "website.git"
    identity = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]
    package = json.loads((web / cs.SITE_PACKAGE).read_text(encoding="utf-8"))
    _write_json(web / cs.SITE_PACKAGE, {**package, "version": "0.3.0"})
    _git(*identity, "commit", "-q", "-am", "prepared website release", cwd=web)
    fake = RealGitRunner(workspace)
    prepared = fake.head("web")

    rel = _prepare(fake, website_ref=prepared)
    assert rel["web_sha"] == prepared
    images = _release(fake, app_sha=rel["app_sha"], website_sha=prepared)
    cs.deploy(
        fake,
        workspace,
        repository=REPO,
        app_sha=rel["app_sha"],
        release_sha=images["release_sha"],
        expected_master=rel["master_sha"],
    )
    assert _git("rev-parse", "master", cwd=origin) == images["release_sha"] != prepared

    # The next push to app main: a fresh checkout of the same prepared ref.
    _git(*identity, "commit", "-q", "--allow-empty", "-m", "next app commit", cwd=app)
    _git("checkout", "-q", "--detach", prepared, cwd=web)
    fake.events.clear()
    with pytest.raises(cs.ReleaseError, match="master already contains this prepared ref.*CLOUD_SYNC_WEBSITE_REF"):
        _prepare(fake, website_ref=prepared)
    assert fake.events == []
    assert fake.head("web") == prepared
    assert _git("rev-parse", "master", cwd=origin) == images["release_sha"]


def test_a_release_whose_website_master_moved_pushes_nothing(real_repos: Path, tmp_path: Path) -> None:
    workspace = real_repos
    fake = RealGitRunner(workspace)
    rel = _prepare(fake, website_ref="")
    images = _release(fake, app_sha=rel["app_sha"], website_sha=rel["web_sha"])
    other = tmp_path / "other"
    _git("clone", "-q", str(tmp_path / "website.git"), str(other))
    (other / "late.txt").write_text("someone else\n", encoding="utf-8")
    _git("add", "late.txt", cwd=other)
    _git("-c", "user.name=x", "-c", "user.email=x@example.invalid", "commit", "-q", "-m", "late", cwd=other)
    _git("push", "-q", "origin", "HEAD:master", cwd=other)
    with pytest.raises(cs.ReleaseError, match="Website master moved"):
        cs.deploy(
            fake,
            workspace,
            repository=REPO,
            app_sha=rel["app_sha"],
            release_sha=images["release_sha"],
            expected_master=rel["master_sha"],
        )
    assert _git("log", "-1", "--format=%s", "master", cwd=tmp_path / "website.git") == "late"
