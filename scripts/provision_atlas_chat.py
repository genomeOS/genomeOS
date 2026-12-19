#!/usr/bin/env python3
"""Provision and deploy the read-only published-map assistant on Cloud Run (#436, #433; map
assistant design 2026-12-19 §7 and §8; docs/atlas-map-assistant.md).

    python scripts/provision_atlas_chat.py --project <project>            # prints the plan, runs nothing
    python scripts/provision_atlas_chat.py --project <project> --apply    # runs it

The owner runs this with their own login (docs/repo-gcloud-auth.md). In order, it sets up:

1. the APIs the service needs, enabling only the missing ones;
2. the service account ``atlas-chat``, holding ``roles/aiplatform.user`` and the read-only
   ``roles/monitoring.viewer`` on the project and no other project-wide role (another one stops the
   run: needs-human-decision);
3. the secret ``atlas-chat-session-secret``, created once from 48 random bytes (base64url) piped to
   gcloud on stdin, never printed, never read back and never rotated here; ``atlas-chat`` gets
   ``roles/secretmanager.secretAccessor`` on that secret only;
4. the Artifact Registry repository ``atlas-chat`` (Docker, immutable tags);
5. the image, built by Cloud Build from ``Dockerfile.chat`` (deploy/atlas-chat/cloudbuild.yaml) and
   tagged with a digest of the committed files it is made from. It is built only when that tag is
   missing, and never from a tree with uncommitted changes to those files;
6. the Cloud Run service ``atlas-chat``: one instance at most, none when idle, a modest concurrency,
   the app's settings and secret, the dedicated account, and invocation by anyone. It is redeployed
   only when a setting differs;
7. the Vertex AI quota backstop: when the project has an adjustable per-project generate-content
   requests-per-minute quota for the model, a preference at ``QUOTA_RPM``. Google documents none for
   Gemini 2.0+ models on Standard PayGo, and then the run says so and goes on: the app's own call
   budget is the cap (design §7);
8. an exclusion on the ``_Default`` log sink, so Cloud Run's request logs for this service (visitor
   IP address, user agent) are not stored. The app's own log line carries no address or content.

It ends by printing the service URL. Idempotent: every step reads the current state and changes only
what differs. Dry-run is the default and prints every command; reads report "absent". ``--apply``
runs them. The assistant has its own project (design decision 2), so the id comes from
``--project`` or ``$ATLAS_CHAT_GCP_PROJECT`` — never from the Atlas web project's own variable —
and is never stored in git. Every command goes through scripts/gcloud_repo.py.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.atlas_web_gcloud import WRAPPER, Gcloud, GcloudError, GcloudResult  # noqa: E402

REGION = "us-east1"
APIS = (
    "aiplatform.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "cloudbuild.googleapis.com",
    "artifactregistry.googleapis.com",
)
SERVICE = "atlas-chat"
SERVICE_ACCOUNT_ID = "atlas-chat"
#: ``monitoring.viewer`` is read-only and is only how a restarted instance seeds the day's spend
#: from ``publisher/online_serving/token_count`` (design §7.7, genomeos/chat/monitoring.py).
PROJECT_ROLES = ("roles/aiplatform.user", "roles/monitoring.viewer")
SECRET = "atlas-chat-session-secret"
SECRET_ROLE = "roles/secretmanager.secretAccessor"
#: Decoded length of the session-signing key; the app requires at least 32 bytes.
SECRET_BYTES = 48
REPOSITORY = "atlas-chat"
IMAGE_NAME = "atlas-chat"
LABEL_KEY = "genomeos-purpose"
LABEL_VALUE = "atlas-chat"
SOURCE_LABEL = "genomeos-source"
#: The model the app defaults to (genomeos/chat/provider.py). GA on the global endpoint (design §5);
#: the owner chose Flash-Lite on 2026-12-19, which sets the daily budget at 200 calls (§7.3).
DEFAULT_MODEL = "gemini-3.1-flash-lite"
#: The production site: website/astro.config.mjs ``site`` and Dockerfile.chat's ATLAS_CHAT_ORIGINS.
PRODUCTION_ORIGIN = "https://genome-os.org"
# Cloud Run sizing (design §7). The app runs at most two provider calls at once; the rest of its
# requests are cheap, so four concurrent requests per instance leave room without queueing.
MAX_INSTANCES = 1
MIN_INSTANCES = 0
CONCURRENCY = 4
CPU = "1"
MEMORY = "512Mi"
TIMEOUT_S = 60
PORT = 8011  # Dockerfile.chat's CMD binds 8011
# Vertex AI quota backstop (design §7). Pinned gcloud 498 has the Cloud Quotas commands in alpha only.
QUOTAS = ("alpha", "quotas")
QUOTA_SERVICE = "aiplatform.googleapis.com"
QUOTA_METRIC = (
    "aiplatform.googleapis.com/global_generate_content_requests_per_minute_per_project_per_base_model"
)
QUOTA_RPM = 4
QUOTA_PREFERENCE = "atlas-chat-generate-content-rpm"
BUILD_CONFIG = "deploy/atlas-chat/cloudbuild.yaml"
BUILD_IGNORE = "deploy/atlas-chat/gcloudignore"
#: What the build uploads and the image is made from: the source digest is over these paths.
BUILD_INPUTS = (
    "Dockerfile.chat",
    "Dockerfile.chat.dockerignore",
    "pyproject.toml",
    "requirements.lock",
    "README.md",
    "LICENSE",
    "genomeos",
    "website/public/data/atlas/catalog.json",
    "website/src/atlas/public-artifacts.json",
    "deploy/atlas-chat",
)
LOG_EXCLUSION = "atlas-chat-request-logs"
LOG_EXCLUSION_FILTER = (
    f'resource.type="cloud_run_revision" AND resource.labels.service_name="{SERVICE}" '
    'AND log_id("run.googleapis.com/requests")'
)
_PROJECT = re.compile(r"[a-z][a-z0-9-]{4,61}[a-z0-9]")
_MODEL = re.compile(r"gemini-[a-z0-9.-]+")
#: IAM is eventually consistent: a just-created account, or a just-granted secret role, can be
#: refused for a minute or more. Only these messages are retried; any other failure is final.
_PROPAGATING = re.compile(r"does not exist|Permission denied on secret", re.IGNORECASE)
PROPAGATION_DELAYS_S = (10, 20, 30, 30, 30)


class ProvisionError(RuntimeError):
    """A step found a state it will not change on its own, or a change failed."""


class ChatGcloud(Gcloud):
    """``Gcloud`` plus one change that reads its payload from stdin, so a secret is never an argument."""

    def mutate_with_input(self, arguments: Sequence[str], payload: Callable[[], str]) -> GcloudResult:
        self._say("DRY-RUN" if self.dry_run else "RUN", arguments)
        if self.dry_run:
            return GcloudResult(0, "", "")
        return self._execute_with_input(arguments, payload())

    def _execute_with_input(self, arguments: Sequence[str], payload: str) -> GcloudResult:
        completed = subprocess.run(
            [sys.executable, str(WRAPPER), "run", *arguments],
            cwd=ROOT,
            input=payload,
            capture_output=True,
            text=True,
            check=False,
        )
        return GcloudResult(completed.returncode, completed.stdout, completed.stderr)


def mutate(gcloud: Gcloud, arguments: Sequence[str]) -> GcloudResult:
    result = gcloud.mutate(arguments)
    if result.returncode != 0:
        raise ProvisionError(f"{Gcloud.display(arguments)} failed: {result.stderr.strip()}")
    return result


def mutate_after_propagation(
    gcloud: Gcloud, arguments: Sequence[str], sleep: Callable[[float], None] = time.sleep
) -> GcloudResult:
    """``mutate``, retrying only while a just-created account is still propagating."""
    for delay in (*PROPAGATION_DELAYS_S, None):
        result = gcloud.mutate(arguments)
        if result.returncode == 0:
            return result
        if delay is None or not _PROPAGATING.search(result.stderr):
            break
        print(f"waiting {delay}s for IAM to propagate: {result.stderr.strip().splitlines()[-1]}")
        sleep(delay)
    raise ProvisionError(f"{Gcloud.display(arguments)} failed: {result.stderr.strip()}")


def listing(gcloud: Gcloud, arguments: Sequence[str]) -> list[dict[str, Any]]:
    """A JSON-array read; empty under dry-run, where nothing is read."""
    result = gcloud.query(arguments)
    if gcloud.dry_run:
        return []
    if result.returncode != 0:
        raise GcloudError(f"{Gcloud.display(arguments)} failed: {result.stderr.strip()}")
    try:
        value = json.loads(result.stdout or "[]")
    except json.JSONDecodeError as error:
        raise ProvisionError(f"{Gcloud.display(arguments)} printed no JSON ({error})") from error
    if not isinstance(value, list):
        raise ProvisionError(f"{Gcloud.display(arguments)} printed {result.stdout[:200]!r}, not a list")
    return value


def ensure_apis(gcloud: Gcloud, project: str, apis: Iterable[str], report: list[str]) -> None:
    listed = listing(gcloud, ["services", "list", "--enabled", f"--project={project}", "--format=json"])
    enabled = {(item.get("config") or {}).get("name") for item in listed}
    missing = [api for api in apis if api not in enabled]
    if missing:
        mutate(gcloud, ["services", "enable", *missing, f"--project={project}"])
        report.append(f"APIs: enabled {', '.join(missing)}")
    else:
        report.append("APIs: all required APIs already enabled")


def ensure_service_account(gcloud: Gcloud, project: str, report: list[str]) -> str:
    email = f"{SERVICE_ACCOUNT_ID}@{project}.iam.gserviceaccount.com"
    current = gcloud.describe(
        ["iam", "service-accounts", "describe", email, f"--project={project}", "--format=json"]
    )
    if current is None:
        mutate(
            gcloud,
            [
                "iam",
                "service-accounts",
                "create",
                SERVICE_ACCOUNT_ID,
                f"--project={project}",
                "--display-name=Atlas map assistant",
                "--description=Runtime identity of the atlas-chat Cloud Run service: calls Gemini on "
                "Vertex AI and reads its one session-signing secret (docs/atlas-map-assistant.md)",
            ],
        )
        report.append(f"service account {SERVICE_ACCOUNT_ID}: created")
    elif current.get("disabled"):
        raise ProvisionError(f"service account {SERVICE_ACCOUNT_ID} is disabled: needs-human-decision")
    else:
        report.append(f"service account {SERVICE_ACCOUNT_ID}: exists")
    return email


def roles_of(policy: Mapping[str, Any], member: str) -> set[str]:
    return {
        str(binding.get("role"))
        for binding in policy.get("bindings", [])
        if member in binding.get("members", [])
    }


def ensure_member(
    gcloud: Gcloud,
    *,
    read: Sequence[str],
    add: Sequence[str],
    member: str,
    roles: Sequence[str],
    label: str,
    report: list[str],
    only: bool = False,
) -> None:
    """``member`` holds every one of ``roles`` on the resource; with ``only``, nothing else there."""
    held = roles_of(gcloud.describe(read) or {}, member)
    extra = sorted(held - set(roles)) if only else []
    if extra:
        raise ProvisionError(
            f"{member} also holds {', '.join(extra)} on {label}; it may hold only {', '.join(roles)}: "
            "needs-human-decision"
        )
    for role in roles:
        if role in held:
            report.append(f"IAM on {label}: {member} already has {role}")
            continue
        mutate_after_propagation(gcloud, [*add, f"--member={member}", f"--role={role}"])
        report.append(f"IAM on {label}: {member} granted {role}")


def ensure_project_role(gcloud: Gcloud, project: str, member: str, report: list[str]) -> None:
    ensure_member(
        gcloud,
        read=["projects", "get-iam-policy", project, "--format=json"],
        add=["projects", "add-iam-policy-binding", project, "--condition=None"],
        member=member,
        roles=PROJECT_ROLES,
        label="the project",
        report=report,
        only=True,
    )


def new_secret_value() -> str:
    """48 random bytes as unpadded base64url (64 characters). Never printed or logged."""
    return base64.urlsafe_b64encode(secrets.token_bytes(SECRET_BYTES)).rstrip(b"=").decode()


def ensure_secret(gcloud: ChatGcloud, project: str, member: str, report: list[str]) -> str:
    """The secret exists with an enabled version; returns that version's number (``latest`` in dry-run)."""
    scope = f"--project={project}"
    if gcloud.describe(["secrets", "describe", SECRET, scope, "--format=json"]) is None:
        create = [
            "secrets",
            "create",
            SECRET,
            scope,
            "--replication-policy=automatic",
            f"--labels={LABEL_KEY}={LABEL_VALUE}",
            "--data-file=-",
        ]
        result = gcloud.mutate_with_input(create, new_secret_value)
        if result.returncode != 0:
            raise ProvisionError(f"{Gcloud.display(create)} failed: {result.stderr.strip()}")
        report.append(f"secret {SECRET}: created from {SECRET_BYTES} random bytes (value not shown)")
    else:
        report.append(f"secret {SECRET}: exists (not rotated)")
    versions = listing(
        gcloud,
        ["secrets", "versions", "list", SECRET, scope, "--filter=state=ENABLED", "--format=json"],
    )
    numbers = sorted(int(str(item.get("name", "")).rsplit("/", 1)[-1]) for item in versions)
    if not gcloud.dry_run and not numbers:
        raise ProvisionError(f"secret {SECRET} has no enabled version: needs-human-decision")
    ensure_member(
        gcloud,
        read=["secrets", "get-iam-policy", SECRET, scope, "--format=json"],
        add=["secrets", "add-iam-policy-binding", SECRET, scope],
        member=member,
        roles=(SECRET_ROLE,),
        label=f"secret {SECRET}",
        report=report,
    )
    return str(numbers[-1]) if numbers else "latest"


def ensure_repository(gcloud: Gcloud, project: str, report: list[str]) -> str:
    scope = [f"--location={REGION}", f"--project={project}"]
    current = gcloud.describe(["artifacts", "repositories", "describe", REPOSITORY, *scope, "--format=json"])
    if current is None:
        mutate(
            gcloud,
            [
                "artifacts",
                "repositories",
                "create",
                REPOSITORY,
                *scope,
                "--repository-format=docker",
                "--immutable-tags",
                f"--labels={LABEL_KEY}={LABEL_VALUE}",
                "--description=Map assistant images (Dockerfile.chat), tagged by commit",
            ],
        )
        report.append(f"repository {REPOSITORY}: created")
    elif str(current.get("format")) != "DOCKER":
        raise ProvisionError(f"repository {REPOSITORY} has format {current.get('format')}, not DOCKER")
    else:
        report.append(f"repository {REPOSITORY}: exists")
    return f"{REGION}-docker.pkg.dev/{project}/{REPOSITORY}/{IMAGE_NAME}"


def git(*arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()


def source_revision() -> tuple[str, str, list[str]]:
    """The checked-out commit; a digest of the build inputs in it, which tags the image (so a commit
    that changes none of them neither rebuilds nor redeploys); and the inputs that differ from it."""
    tree = git("ls-tree", "-r", "HEAD", "--", *BUILD_INPUTS)
    digest = "src-" + hashlib.sha256(tree.encode()).hexdigest()[:32]
    changed = git("status", "--porcelain", "--untracked-files=all", "--", *BUILD_INPUTS)
    return git("rev-parse", "HEAD"), digest, [line[3:] for line in changed.splitlines() if line]


def ensure_image(gcloud: Gcloud, project: str, image: str, tag: str, revision: str, report: list[str]) -> str:
    reference = f"{image}:{tag}"
    describe = ["artifacts", "docker", "images", "describe", reference, "--format=json"]
    if gcloud.describe(describe) is not None:
        report.append(f"image {IMAGE_NAME}:{tag}: exists, not rebuilt")
        return reference
    mutate(
        gcloud,
        [
            "builds",
            "submit",
            f"--project={project}",
            f"--region={REGION}",
            f"--config={BUILD_CONFIG}",
            f"--ignore-file={BUILD_IGNORE}",
            f"--substitutions=_IMAGE={reference},_REVISION={revision}",
            ".",
        ],
    )
    if not gcloud.dry_run and gcloud.describe(describe) is None:
        raise ProvisionError(f"the build finished but {reference} is not in the repository")
    report.append(f"image {IMAGE_NAME}:{tag}: built from Dockerfile.chat at {revision[:12]}")
    return reference


def service_settings(project: str, model: str, account: str, version: str) -> dict[str, Any]:
    """What the deployed service must hold; ``deploy_args`` and ``service_drift`` both read it."""
    return {
        "account": account,
        "env": {
            "ATLAS_CHAT_GCP_PROJECT": project,
            "ATLAS_CHAT_ORIGINS": PRODUCTION_ORIGIN,
            "ATLAS_CHAT_MODEL": model,
            "ATLAS_CHAT_COOKIE_SECURE": "true",
            # The day's budget seeds from the token metric, so a restart does not reset it (§7.7).
            "ATLAS_CHAT_BUDGET_SEED": "monitoring",
        },
        "secrets": {"ATLAS_CHAT_SESSION_SECRET": (SECRET, version)},
    }


def deploy_args(project: str, reference: str, settings: Mapping[str, Any], tag: str) -> list[str]:
    env = ",".join(f"{key}={value}" for key, value in settings["env"].items())
    secret_refs = ",".join(f"{key}={name}:{v}" for key, (name, v) in settings["secrets"].items())
    return [
        "run",
        "deploy",
        SERVICE,
        f"--project={project}",
        f"--region={REGION}",
        f"--image={reference}",
        f"--service-account={settings['account']}",
        f"--max-instances={MAX_INSTANCES}",
        f"--min-instances={MIN_INSTANCES}",
        f"--concurrency={CONCURRENCY}",
        f"--cpu={CPU}",
        f"--memory={MEMORY}",
        f"--timeout={TIMEOUT_S}",
        f"--port={PORT}",
        "--ingress=all",
        "--allow-unauthenticated",
        f"--set-env-vars={env}",
        f"--set-secrets={secret_refs}",
        f"--labels={LABEL_KEY}={LABEL_VALUE},{SOURCE_LABEL}={tag}",
    ]


def service_drift(current: Mapping[str, Any], reference: str, settings: Mapping[str, Any]) -> list[str]:
    """What differs between the deployed service (``run services describe``) and ``settings``."""
    template = (current.get("spec") or {}).get("template") or {}
    annotations = (template.get("metadata") or {}).get("annotations") or {}
    spec = template.get("spec") or {}
    container = (spec.get("containers") or [{}])[0]
    env = {item.get("name"): item for item in container.get("env") or []}
    limits = (container.get("resources") or {}).get("limits") or {}
    ports = container.get("ports") or [{}]
    expected: dict[str, tuple[Any, Any]] = {
        "image": (reference, container.get("image")),
        "service account": (settings["account"], spec.get("serviceAccountName")),
        "max instances": (str(MAX_INSTANCES), annotations.get("autoscaling.knative.dev/maxScale")),
        "min instances": (str(MIN_INSTANCES), annotations.get("autoscaling.knative.dev/minScale", "0")),
        "concurrency": (CONCURRENCY, spec.get("containerConcurrency")),
        "timeout": (TIMEOUT_S, spec.get("timeoutSeconds")),
        "port": (PORT, ports[0].get("containerPort")),
        "cpu": (CPU, {"1000m": "1"}.get(str(limits.get("cpu")), limits.get("cpu"))),
        "memory": (MEMORY, limits.get("memory")),
        "purpose label": (LABEL_VALUE, ((current.get("metadata") or {}).get("labels") or {}).get(LABEL_KEY)),
    }
    for key, value in settings["env"].items():
        expected[key] = (value, (env.get(key) or {}).get("value"))
    for key, (name, version) in settings["secrets"].items():
        ref = ((env.get(key) or {}).get("valueFrom") or {}).get("secretKeyRef") or {}
        expected[key] = (f"{name}:{version}", f"{ref.get('name')}:{ref.get('key')}")
    drift = [
        f"{name} is {have!r}, expected {want!r}" for name, (want, have) in expected.items() if want != have
    ]
    unexpected = sorted(set(env) - set(settings["env"]) - set(settings["secrets"]))
    if unexpected:
        drift.append(f"unexpected settings {', '.join(unexpected)}")
    return drift


def describe_service(gcloud: Gcloud, scope: Sequence[str]) -> dict[str, Any] | None:
    """``run services describe``; ``None`` when absent. Cloud Run says "Cannot find service", which
    ``Gcloud.describe`` does not read as a 404."""
    arguments = ["run", "services", "describe", SERVICE, *scope, "--format=json"]
    try:
        return gcloud.describe(arguments)
    except GcloudError as error:
        if "(gcloud.run.services.describe) Cannot find service" in str(error):
            return None
        raise


def ensure_service(
    gcloud: Gcloud,
    project: str,
    reference: str,
    settings: Mapping[str, Any],
    tag: str,
    report: list[str],
) -> str:
    scope = [f"--region={REGION}", f"--project={project}"]
    current = describe_service(gcloud, scope)
    drift = ["absent"] if current is None else service_drift(current, reference, settings)
    if drift:
        mutate_after_propagation(gcloud, deploy_args(project, reference, settings, tag))
        report.append(f"service {SERVICE}: deployed ({'; '.join(drift)})")
        current = describe_service(gcloud, scope)
        if not gcloud.dry_run:
            left = ["absent"] if current is None else service_drift(current, reference, settings)
            if left:
                raise ProvisionError(f"service {SERVICE} after deploy: {'; '.join(left)}")
    else:
        report.append(f"service {SERVICE}: deployed and current ({tag})")
    ensure_member(
        gcloud,
        read=["run", "services", "get-iam-policy", SERVICE, *scope, "--format=json"],
        add=["run", "services", "add-iam-policy-binding", SERVICE, *scope],
        member="allUsers",
        roles=("roles/run.invoker",),
        label=f"service {SERVICE}",
        report=report,
    )
    return str(((current or {}).get("status") or {}).get("url") or "<printed on a real run>")


def ensure_quota(gcloud: Gcloud, project: str, model: str, report: list[str]) -> None:
    """A preference of ``QUOTA_RPM`` on the model's per-project quota, when the project has one."""
    scope = f"--project={project}"
    listed = [*QUOTAS, "info", "list", f"--service={QUOTA_SERVICE}", scope, "--format=json"]
    try:
        infos = listing(gcloud, [*listed, f'--filter=metric="{QUOTA_METRIC}"'])
    except GcloudError as error:
        report.append(
            f"warning: could not read Vertex AI quotas ({str(error).splitlines()[-1][:160]}); install the "
            "component with `python scripts/gcloud_repo.py run components install alpha`, or set the "
            "quota in the console (design §7). The app's call budget still caps spend."
        )
        return
    if gcloud.dry_run:
        report.append(f"quota: on a real run, a {QUOTA_RPM}/min preference if {model} has its own quota")
        return
    for info in infos:
        if info.get("isFixed") or "base_model" not in (info.get("dimensions") or []):
            continue
        for row in info.get("dimensionsInfos") or []:
            if (row.get("dimensions") or {}).get("base_model") == model:
                set_quota_preference(gcloud, project, model, str(info["quotaId"]), report)
                return
    report.append(
        f"quota: the project has no adjustable per-project generate-content quota for {model} "
        "(Standard PayGo, design §7); nothing set. The app's call budget is the cap."
    )


def set_quota_preference(gcloud: Gcloud, project: str, model: str, quota_id: str, report: list[str]) -> None:
    scope = f"--project={project}"
    current = gcloud.describe([*QUOTAS, "preferences", "describe", QUOTA_PREFERENCE, scope, "--format=json"])
    preferred = ((current or {}).get("quotaConfig") or {}).get("preferredValue")
    if current is not None and str(preferred) == str(QUOTA_RPM):
        report.append(f"quota {quota_id} for {model}: preference already {QUOTA_RPM}/min")
        return
    mutate(
        gcloud,
        [
            *QUOTAS,
            "preferences",
            "update",
            QUOTA_PREFERENCE,
            f"--service={QUOTA_SERVICE}",
            scope,
            f"--quota-id={quota_id}",
            f"--preferred-value={QUOTA_RPM}",
            f"--dimensions=base_model={model}",
            "--allow-missing",
            "--allow-high-percentage-quota-decrease",
            "--justification=Cost backstop for the genomeOS map assistant",
        ],
    )
    report.append(f"quota {quota_id} for {model}: preference set to {QUOTA_RPM}/min")


def ensure_log_exclusion(gcloud: Gcloud, project: str, report: list[str]) -> None:
    scope = f"--project={project}"
    sink = gcloud.describe(["logging", "sinks", "describe", "_Default", scope, "--format=json"]) or {}
    exclusions = {item.get("name"): item for item in sink.get("exclusions") or []}
    present = exclusions.get(LOG_EXCLUSION)
    if present and present.get("filter") == LOG_EXCLUSION_FILTER and not present.get("disabled"):
        report.append(f"log exclusion {LOG_EXCLUSION}: in place")
        return
    flag = "--update-exclusion" if present else "--add-exclusion"
    value = f"name={LOG_EXCLUSION},filter={LOG_EXCLUSION_FILTER}"
    if present:
        value += ",disabled=false"
    else:
        value += ",description=Map assistant request logs carry visitor IP addresses"
    mutate(gcloud, ["logging", "sinks", "update", "_Default", scope, f"{flag}={value}"])
    report.append(f"log exclusion {LOG_EXCLUSION}: {'updated' if present else 'added'}")


def provision(gcloud: ChatGcloud, project: str, model: str, report: list[str]) -> str:
    revision, tag, changed = source_revision()
    if changed:
        message = f"build inputs differ from {revision[:12]}: {', '.join(changed)}; commit them first"
        if not gcloud.dry_run:
            raise ProvisionError(message)
        report.append(f"warning: {message}")
    ensure_apis(gcloud, project, APIS, report)
    account = ensure_service_account(gcloud, project, report)
    member = f"serviceAccount:{account}"
    ensure_project_role(gcloud, project, member, report)
    version = ensure_secret(gcloud, project, member, report)
    image = ensure_repository(gcloud, project, report)
    reference = ensure_image(gcloud, project, image, tag, revision, report)
    settings = service_settings(project, model, account, version)
    url = ensure_service(gcloud, project, reference, settings, tag, report)
    ensure_quota(gcloud, project, model, report)
    ensure_log_exclusion(gcloud, project, report)
    return url


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Provision and deploy the map assistant (atlas-chat).")
    parser.add_argument(
        "--project", help="GCP project id for the assistant (default: $ATLAS_CHAT_GCP_PROJECT)"
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini model id (default {DEFAULT_MODEL})")
    parser.add_argument("--apply", action="store_true", help="run the commands; without it, only print them")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    project = args.project or os.environ.get("ATLAS_CHAT_GCP_PROJECT")
    if not project:
        print(
            "error: pass --project or set ATLAS_CHAT_GCP_PROJECT; the assistant runs in its own "
            "project and project ids are not stored in git",
            file=sys.stderr,
        )
        return 2
    if not _PROJECT.fullmatch(project) or not _MODEL.fullmatch(args.model):
        print(
            f"error: {project!r} is not a project id, or {args.model!r} not a Gemini model id",
            file=sys.stderr,
        )
        return 2
    gcloud = ChatGcloud(dry_run=not args.apply)
    if gcloud.dry_run:
        print("Dry run: nothing is changed. Pass --apply to run these commands.")
    report: list[str] = []
    try:
        url = provision(gcloud, project, args.model, report)
    except (ProvisionError, GcloudError) as error:
        print("\n".join(report))
        print(f"error: {error}", file=sys.stderr)
        return 1
    print("\n".join(report))
    print(f"service URL: {url}")
    print(
        "next (design §8): run the live checks against this URL, map api.genome-os.org to the service, "
        "then set PUBLIC_ATLAS_CHAT_URL=https://api.genome-os.org for the Pages build"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
