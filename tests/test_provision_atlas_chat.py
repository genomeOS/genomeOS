"""Provisioning the map assistant on Cloud Run (#436; map assistant design 2026-12-19 §7, §8).

Nothing reaches GCP: dry-run executes nothing, and --apply runs against FakeCloud, which stands in
for every wrapped gcloud call and keeps just enough state to show that a second run changes nothing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from scripts import provision_atlas_chat as chat
from scripts.atlas_web_gcloud import Gcloud, GcloudResult

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "example-project"
EMAIL = f"atlas-chat@{PROJECT}.iam.gserviceaccount.com"
MEMBER = f"serviceAccount:{EMAIL}"
TAG = "src-" + "a" * 32
REVISION = "b" * 40
IMAGE = f"us-east1-docker.pkg.dev/{PROJECT}/atlas-chat/atlas-chat:{TAG}"
SECRET_VALUE = "s3cr3t-value-that-must-never-be-printed"
MUTATIONS = ("create", "enable", "add-iam-policy-binding", "submit", "deploy", "update")
Capsys = pytest.CaptureFixture[str]


def flags(arguments: list[str]) -> dict[str, str]:
    return dict(arg[2:].split("=", 1) for arg in arguments if arg.startswith("--") and "=" in arg)


def policy(bindings: dict[str, set[str]]) -> str:
    return json.dumps({"bindings": [{"role": r, "members": sorted(m)} for r, m in bindings.items() if m]})


class FakeCloud:
    """The state behind the gcloud commands the script runs, and a log of those commands."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.stdin: list[str] = []
        self.apis: set[str] = set()
        self.accounts: set[str] = set()
        self.project_iam: dict[str, set[str]] = {}
        self.secret_versions: list[int] | None = None
        self.secret_iam: dict[str, set[str]] = {}
        self.repository: str | None = None
        self.images: set[str] = set()
        self.service: dict[str, Any] | None = None
        self.service_iam: dict[str, set[str]] = {}
        self.quota_infos: list[dict[str, Any]] | None = []
        self.preference: dict[str, Any] | None = None
        self.exclusions: list[dict[str, Any]] = []

    @staticmethod
    def ok(value: object = "") -> GcloudResult:
        return GcloudResult(0, value if isinstance(value, str) else json.dumps(value), "")

    @staticmethod
    def missing(command: str, message: str = "NOT_FOUND: not found") -> GcloudResult:
        return GcloudResult(1, "", f"ERROR: (gcloud.{command}) {message}\n")

    def grant(self, bindings: dict[str, set[str]], arguments: list[str]) -> GcloudResult:
        given = flags(arguments)
        bindings.setdefault(given["role"], set()).add(given["member"])
        return self.ok()

    def execute(self, arguments: list[str], payload: str | None = None) -> GcloudResult:
        self.calls.append(list(arguments))
        if payload is not None:
            self.stdin.append(payload)
        given = flags(arguments)
        match arguments:
            case ["services", "list", *_]:
                return self.ok([{"config": {"name": api}} for api in sorted(self.apis)])
            case ["services", "enable", *rest]:
                self.apis.update(arg for arg in rest if not arg.startswith("--"))
                return self.ok()
            case ["iam", "service-accounts", "describe", email, *_]:
                return self.ok({"email": email}) if email in self.accounts else self.missing("iam")
            case ["iam", "service-accounts", "create", account_id, *_]:
                self.accounts.add(f"{account_id}@{PROJECT}.iam.gserviceaccount.com")
                return self.ok()
            case ["projects", "get-iam-policy", *_]:
                return self.ok(policy(self.project_iam))
            case ["projects", "add-iam-policy-binding", *_]:
                return self.grant(self.project_iam, arguments)
            case ["secrets", "describe", *_]:
                return self.ok({}) if self.secret_versions is not None else self.missing("secrets.describe")
            case ["secrets", "create", *_]:
                assert given["data-file"] == "-" and payload, "the value arrives on stdin only"
                self.secret_versions = [1]
                return self.ok()
            case ["secrets", "versions", "list", *_]:
                names = [f"projects/1/secrets/{chat.SECRET}/versions/{v}" for v in self.secret_versions or []]
                return self.ok([{"name": name} for name in names])
            case ["secrets", "get-iam-policy", *_]:
                return self.ok(policy(self.secret_iam))
            case ["secrets", "add-iam-policy-binding", *_]:
                return self.grant(self.secret_iam, arguments)
            case ["artifacts", "repositories", "describe", *_]:
                if self.repository is None:
                    return self.missing("artifacts.repositories.describe")
                return self.ok({"format": self.repository})
            case ["artifacts", "repositories", "create", *_]:
                self.repository = given["repository-format"].upper()
                return self.ok()
            case ["artifacts", "docker", "images", "describe", reference, *_]:
                if reference in self.images:
                    return self.ok({"image_summary": {}})
                return self.missing("artifacts.docker.images.describe", f"Image '{reference}' not found")
            case ["builds", "submit", *_]:
                self.images.add(
                    dict(item.split("=", 1) for item in given["substitutions"].split(","))["_IMAGE"]
                )
                return self.ok()
            case ["run", "services", "describe", *_]:
                if self.service is None:
                    return self.missing("run.services.describe", "Cannot find service [atlas-chat]")
                return self.ok(self.service)
            case ["run", "deploy", *_]:
                self.service = deployed(given)
                return self.ok()
            case ["run", "services", "get-iam-policy", *_]:
                return self.ok(policy(self.service_iam))
            case ["run", "services", "add-iam-policy-binding", *_]:
                return self.grant(self.service_iam, arguments)
            case ["alpha", "quotas", "info", "list", *_]:
                if self.quota_infos is None:
                    return GcloudResult(1, "", "ERROR: (gcloud) This prompt could not be answered\n")
                return self.ok(self.quota_infos)
            case ["alpha", "quotas", "preferences", "describe", *_]:
                return self.ok(self.preference) if self.preference else self.missing("alpha.quotas")
            case ["alpha", "quotas", "preferences", "update", *_]:
                self.preference = {"quotaConfig": {"preferredValue": given["preferred-value"]}}
                return self.ok()
            case ["logging", "sinks", "describe", "_Default", *_]:
                return self.ok({"name": "_Default", "exclusions": self.exclusions})
            case ["logging", "sinks", "update", "_Default", *_]:
                spec = given.get("add-exclusion") or given["update-exclusion"]
                name, rest = spec.removeprefix("name=").split(",filter=", 1)
                self.exclusions = [{"name": name, "filter": re.split(r",(?:description|disabled)=", rest)[0]}]
                return self.ok()
        raise AssertionError(f"unexpected gcloud call: {arguments}")


def deployed(given: dict[str, str]) -> dict[str, Any]:
    """The `run services describe` document for the service `run deploy` was given."""
    env = [
        dict(zip(("name", "value"), item.split("=", 1), strict=True))
        for item in given["set-env-vars"].split(",")
    ]
    for item in given["set-secrets"].split(","):
        key, ref = item.split("=", 1)
        name, version = ref.split(":")
        env.append({"name": key, "valueFrom": {"secretKeyRef": {"name": name, "key": version}}})
    labels = dict(item.split("=", 1) for item in given["labels"].split(","))
    annotations = {"autoscaling.knative.dev/maxScale": given["max-instances"]}
    container = {
        "image": given["image"],
        "env": env,
        "ports": [{"containerPort": int(given["port"])}],
        "resources": {"limits": {"cpu": "1000m", "memory": given["memory"]}},
    }
    return {
        "metadata": {"labels": {**labels, "cloud.googleapis.com/location": "us-east1"}},
        "spec": {
            "template": {
                "metadata": {"annotations": annotations},
                "spec": {
                    "containerConcurrency": int(given["concurrency"]),
                    "timeoutSeconds": int(given["timeout"]),
                    "serviceAccountName": given["service-account"],
                    "containers": [container],
                },
            }
        },
        "status": {"url": "https://atlas-chat-abc123-ue.a.run.app"},
    }


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> FakeCloud:
    fake = FakeCloud()
    monkeypatch.setattr(Gcloud, "_execute", lambda self, arguments: fake.execute(list(arguments)))
    monkeypatch.setattr(
        chat.ChatGcloud,
        "_execute_with_input",
        lambda self, arguments, payload: fake.execute(list(arguments), payload),
    )
    monkeypatch.setattr(chat, "source_revision", lambda: (REVISION, TAG, []))
    monkeypatch.setattr(chat, "new_secret_value", lambda: SECRET_VALUE)
    monkeypatch.setattr(chat, "PROPAGATION_DELAYS_S", ())
    return fake


def mutations(fake: FakeCloud) -> list[list[str]]:
    return [call for call in fake.calls if any(word in call[:5] for word in MUTATIONS)]


def test_dry_run_is_the_default_prints_the_whole_plan_and_runs_nothing(
    cloud: FakeCloud, capsys: Capsys
) -> None:
    assert chat.main(["--project", PROJECT]) == 0
    out = capsys.readouterr().out
    assert cloud.calls == [], "dry-run executes nothing"
    assert "Pass --apply" in out
    for fragment in (
        "services enable " + " ".join(chat.APIS),
        "iam service-accounts create atlas-chat",
        f"--member={MEMBER} --role=roles/aiplatform.user",
        # Read-only, and only so a restart can seed the day's spend (design §7.7).
        f"--member={MEMBER} --role=roles/monitoring.viewer",
        "secrets create atlas-chat-session-secret",
        "--data-file=-",
        f"--member={MEMBER} --role=roles/secretmanager.secretAccessor",
        "artifacts repositories create atlas-chat --location=us-east1",
        "--immutable-tags",
        "builds submit",
        "--config=deploy/atlas-chat/cloudbuild.yaml --ignore-file=deploy/atlas-chat/gcloudignore",
        f"run deploy atlas-chat --project={PROJECT} --region=us-east1 --image={IMAGE}",
        f"--service-account={EMAIL}",
        "--max-instances=1 --min-instances=0 --concurrency=4",
        "--port=8011",
        "--allow-unauthenticated",
        f"ATLAS_CHAT_GCP_PROJECT={PROJECT},ATLAS_CHAT_ORIGINS=https://genome-os.org",
        "ATLAS_CHAT_MODEL=gemini-3.1-flash-lite",
        "ATLAS_CHAT_BUDGET_SEED=monitoring",
        "--set-secrets=ATLAS_CHAT_SESSION_SECRET=atlas-chat-session-secret:",
        "--member=allUsers --role=roles/run.invoker",
        "alpha quotas info list --service=aiplatform.googleapis.com",
        "logging sinks update _Default",
        'log_id("run.googleapis.com/requests")',
    ):
        assert fragment in out, fragment
    for never in ("versions access", "keys create", SECRET_VALUE):
        assert never not in out, never


def test_apply_provisions_a_fresh_project_and_never_shows_the_secret(
    cloud: FakeCloud, capsys: Capsys
) -> None:
    assert chat.main(["--project", PROJECT, "--apply"]) == 0
    captured = capsys.readouterr()
    assert SECRET_VALUE not in captured.out + captured.err
    assert cloud.stdin == [SECRET_VALUE], "the value is piped once, on stdin"
    assert not any(SECRET_VALUE in arg for call in cloud.calls for arg in call)
    assert cloud.project_iam == {"roles/aiplatform.user": {MEMBER}, "roles/monitoring.viewer": {MEMBER}}
    assert cloud.secret_iam == {"roles/secretmanager.secretAccessor": {MEMBER}}
    assert cloud.service_iam == {"roles/run.invoker": {"allUsers"}}
    assert cloud.images == {IMAGE}
    deploy = next(call for call in cloud.calls if call[:2] == ["run", "deploy"])
    assert "--set-secrets=ATLAS_CHAT_SESSION_SECRET=atlas-chat-session-secret:1" in deploy
    assert "service URL: https://atlas-chat-abc123-ue.a.run.app" in captured.out
    assert cloud.exclusions[0]["filter"] == chat.LOG_EXCLUSION_FILTER
    assert "no adjustable per-project generate-content quota" in captured.out


def test_a_second_apply_changes_nothing(cloud: FakeCloud, capsys: Capsys) -> None:
    assert chat.main(["--project", PROJECT, "--apply"]) == 0
    cloud.calls.clear()
    assert chat.main(["--project", PROJECT, "--apply"]) == 0
    out = capsys.readouterr().out
    assert mutations(cloud) == []
    assert "secret atlas-chat-session-secret: exists (not rotated)" in out
    assert "deployed and current" in out


def test_a_changed_setting_redeploys(cloud: FakeCloud, capsys: Capsys) -> None:
    assert chat.main(["--project", PROJECT, "--apply"]) == 0
    assert cloud.service is not None
    cloud.service["spec"]["template"]["metadata"]["annotations"]["autoscaling.knative.dev/maxScale"] = "5"
    cloud.calls.clear()
    assert chat.main(["--project", PROJECT, "--apply"]) == 0
    assert [call[:2] for call in mutations(cloud)] == [["run", "deploy"]]
    assert "max instances is '5', expected '1'" in capsys.readouterr().out


def test_the_quota_preference_is_set_when_the_model_has_its_own_quota(
    cloud: FakeCloud, capsys: Capsys
) -> None:
    cloud.quota_infos = [
        {
            "quotaId": "GlobalGenerateContentRequestsPerMinutePerProjectPerBaseModel",
            "metric": chat.QUOTA_METRIC,
            "isFixed": False,
            "dimensions": ["base_model"],
            "dimensionsInfos": [
                {"dimensions": {"base_model": chat.DEFAULT_MODEL}, "details": {"value": "60"}}
            ],
        }
    ]
    assert chat.main(["--project", PROJECT, "--apply"]) == 0
    update = next(call for call in cloud.calls if call[:4] == ["alpha", "quotas", "preferences", "update"])
    assert "--preferred-value=4" in update
    assert f"--dimensions=base_model={chat.DEFAULT_MODEL}" in update
    assert chat.DEFAULT_MODEL == "gemini-3.1-flash-lite"
    assert "preference set to 4/min" in capsys.readouterr().out


def test_unreadable_quotas_are_a_warning_not_a_failure(cloud: FakeCloud, capsys: Capsys) -> None:
    cloud.quota_infos = None
    assert chat.main(["--project", PROJECT, "--apply"]) == 0
    assert "warning: could not read Vertex AI quotas" in capsys.readouterr().out


def test_an_extra_project_role_stops_the_run(cloud: FakeCloud, capsys: Capsys) -> None:
    cloud.accounts.add(EMAIL)
    cloud.project_iam = {"roles/editor": {MEMBER}}
    assert chat.main(["--project", PROJECT, "--apply"]) == 1
    assert "needs-human-decision" in capsys.readouterr().err
    assert not any(call[:2] == ["run", "deploy"] for call in cloud.calls)


def test_uncommitted_build_inputs_stop_apply(cloud: FakeCloud, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat, "source_revision", lambda: (REVISION, TAG, ["genomeos/chat/api.py"]))
    assert chat.main(["--project", PROJECT, "--apply"]) == 1
    assert cloud.calls == []


def test_the_project_comes_from_the_caller_only(capsys: Capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    """The assistant has its own project (owner decision 2), so the Atlas web project's variable
    is not a default here: only --project or ATLAS_CHAT_GCP_PROJECT names it."""
    monkeypatch.setenv("GENOMEOS_GCP_PROJECT", "some-other-project")
    monkeypatch.delenv("ATLAS_CHAT_GCP_PROJECT", raising=False)
    assert chat.main([]) == 2
    assert "ATLAS_CHAT_GCP_PROJECT" in capsys.readouterr().err
    assert chat.main(["--project", "Not A Project"]) == 2
    monkeypatch.setenv("ATLAS_CHAT_GCP_PROJECT", "Not A Project")
    assert chat.main([]) == 2


def test_the_origin_is_the_production_site_the_image_and_the_site_name() -> None:
    dockerfile = (ROOT / "Dockerfile.chat").read_text()
    astro = (ROOT / "website" / "astro.config.mjs").read_text()
    assert f"ATLAS_CHAT_ORIGINS={chat.PRODUCTION_ORIGIN}" in dockerfile
    assert f"?? '{chat.PRODUCTION_ORIGIN}'" in astro


def test_the_upload_holds_every_file_the_dockerfile_copies() -> None:
    copies = re.findall(r"^COPY (.+) \S+$", (ROOT / "Dockerfile.chat").read_text(), re.MULTILINE)
    sources = [source for line in copies for source in line.split()]
    ignore = (ROOT / chat.BUILD_IGNORE).read_text()
    for source in sources:
        assert any(source == item or source.startswith(f"{item}/") for item in chat.BUILD_INPUTS), source
        assert f"!/{source}" in ignore, source
    assert "--file=Dockerfile.chat" in (ROOT / chat.BUILD_CONFIG).read_text()
