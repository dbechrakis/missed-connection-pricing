"""The release path's guarantees, checked on the files themselves (no network, no Azure, no registry).

A v* tag must deploy only after the registry's @champion is proved to be the frozen file, only through OIDC from the
"production" environment, and must fail unless the live URL reports the expected model. The identity that deploys may
change the flagship's container app and nothing else.
"""
import json
from pathlib import Path

import yaml

from mcp import live

ROOT = Path(__file__).resolve().parents[1]
RELEASE = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
AZURE_LOGIN = "azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906"     # v3.1.0, pinned by commit


def _steps(job):
    return RELEASE["jobs"][job]["steps"]


def _run(job):
    return "\n".join(s.get("run", "") for s in _steps(job))


def test_release_runs_on_version_tags_only():
    on = RELEASE[True] if True in RELEASE else RELEASE["on"]       # YAML 1.1 reads the key `on` as True
    assert on == {"push": {"tags": ["v*"]}}


def test_the_champion_is_checked_before_the_image_is_built():
    names = [s.get("name", "") for s in _steps("image")]
    fetch = next(i for i, n in enumerate(names) if "@champion" in n)
    build = next(i for i, n in enumerate(names) if n.startswith("Build the image"))
    assert fetch < build and "scripts/fetch_champion.py" in _steps("image")[fetch]["run"]
    assert "check_container.py" in _run("image") and "model.sha256=" in _run("image")


def test_deploy_uses_oidc_from_the_production_environment_and_no_azure_secret():
    deploy = RELEASE["jobs"]["deploy"]
    assert deploy["environment"] == "production" and deploy["permissions"]["id-token"] == "write"
    login = next(s for s in deploy["steps"] if s.get("uses", "").startswith("azure/login"))
    assert login["uses"] == AZURE_LOGIN and "client-secret" not in login["with"] and "creds" not in login["with"]
    assert all(v.startswith("${{ vars.") for v in login["with"].values())


def test_the_smoke_test_fails_unless_the_live_url_serves_the_released_model():
    run = _run("deploy")
    assert "/health" in run and "model_sha256" in run and "WANT_VERSION" in run and "exit 1" in run


def test_the_deploy_identity_is_scoped_to_the_container_app_and_the_production_environment():
    script = (ROOT / "deploy" / "azure" / "setup-oidc.sh").read_text(encoding="utf-8")
    assert 'ENVIRONMENT_NAME="production"' in script and ":environment:$ENVIRONMENT_NAME" in script
    assert '--scope "$APP_ID"' in script and "--scope \"/subscriptions" not in script
    assert "client-secret" not in script and "az ad app credential reset" not in script


def test_a_release_image_reports_the_registry_version(tmp_path):
    record = {"registry_name": "workspace.models.missed_connection_pmiss", "version": "3", "alias": "champion",
              "artifact_sha256": "e" * 64, "source": "registry"}
    (tmp_path / "model_version.json").write_text(json.dumps(record))
    assert live.model_version(tmp_path / "model_version.json") == record
    assert live.model_version(tmp_path / "missing.json")["version"] is None
