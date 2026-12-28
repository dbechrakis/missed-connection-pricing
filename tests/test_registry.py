"""The registry round trip, against a local MLflow store: register the frozen model, alias it @champion, fetch it back.

Needs requirements-registry.txt (the `registry` CI job installs it). Without MLflow these tests are skipped, so the main
suite still runs from requirements.lock alone.
"""
import json
import sys
from pathlib import Path

import pytest

mlflow = pytest.importorskip("mlflow")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fetch_champion  # noqa: E402
import register_model  # noqa: E402

NAME = "missed_connection_pmiss"


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    uri = (tmp_path / "mlruns").as_uri()
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri(uri)
    yield tmp_path


def test_register_then_fetch_returns_the_frozen_file_and_records_the_version(store):
    reg = register_model.register(NAME)
    assert reg["alias"] == "champion" and reg["artifact_sha256"] == register_model.sha256(register_model.MODEL)
    out = store / "model_version.json"
    got = fetch_champion.fetch(NAME, out=out)
    assert got == {**reg, "source": "registry"} and json.loads(out.read_text()) == got


def test_registering_the_same_file_twice_reuses_the_version(store):
    assert register_model.register(NAME)["version"] == register_model.register(NAME)["version"] == "1"


def test_a_search_without_tags_as_in_unity_catalog_still_finds_the_version(store, monkeypatch):
    from mlflow.entities.model_registry.model_version_search import ModelVersionSearch
    register_model.register(NAME)
    search = mlflow.MlflowClient.search_model_versions
    monkeypatch.setattr(mlflow.MlflowClient, "search_model_versions", lambda self, *a, **k: [
        ModelVersionSearch(name=v.name, version=v.version, creation_timestamp=v.creation_timestamp)
        for v in search(self, *a, **k)])
    assert register_model.register(NAME)["version"] == "1"


def test_the_run_records_the_published_validation_and_the_training_window(store):
    register_model.register(NAME)
    run = mlflow.search_runs(search_all_experiments=True, output_format="list")[0]
    assert run.data.params["artifact_sha256"] == register_model.sha256(register_model.MODEL)
    assert run.data.params["features"].split(",") == register_model.FEATURES
    assert run.data.metrics["target_loss_ratio"] == 0.65 and 0 < run.data.metrics["holdout_2026_loss_ratio"] < 1


def test_fetch_refuses_a_champion_that_is_not_the_frozen_file(store, tmp_path):
    register_model.register(NAME)
    other = tmp_path / "other.joblib"
    other.write_bytes(register_model.MODEL.read_bytes() + b"x")
    out = tmp_path / "model_version.json"
    with pytest.raises(fetch_champion.ChampionMismatch):
        fetch_champion.fetch(NAME, frozen=other, out=out)
    assert not out.exists()
