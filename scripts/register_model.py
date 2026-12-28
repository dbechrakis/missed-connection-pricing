"""Log the frozen v1 model to an MLflow registry and point the alias @champion at it. No retraining.

    # Databricks Free Edition (Unity Catalog registry), with DATABRICKS_HOST and DATABRICKS_TOKEN set:
    MLFLOW_TRACKING_URI=databricks MLFLOW_REGISTRY_URI=databricks-uc \
        python scripts/register_model.py --name workspace.models.missed_connection_pmiss

    # any other MLflow server or a local store works the same way (the tests use a local one)

The registered artefact is models/pmiss.joblib byte for byte, wrapped as an MLflow pyfunc so Unity Catalog accepts it
(it requires a signature). The run records the file's SHA-256, the training window, the feature list and the
validation numbers already published in VALIDATION.md (read from the price table's payload, which mcp.demo builds from
results/). If a version with the same SHA-256 is already registered, no new version is created: the alias is set on it.

Install with: pip install -r requirements-registry.txt   (kept apart from requirements.lock)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "models" / "pmiss.joblib"
PRICES = ROOT / "site" / "prices.js"
ALIAS = "champion"
EXPERIMENT = "/Shared/missed-connection-pricing"
TRAINING_WINDOW = "GBM fit on 2024-01 to 2025-03, isotonic calibration on 2025-04 to 2025-06"
FEATURES = ["hub", "carrier", "slack_min", "out_hour", "out_dow", "in_arr_hour", "in_delay_mean", "in_late15", "in_cancel"]
# the exact versions the frozen model needs (requirements.lock); written into the logged model's requirements
PIP_REQUIREMENTS = ["scikit-learn==1.9.1", "joblib==1.6.0", "numpy==2.5.4", "scipy==1.18.1", "pandas==3.1.1"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validation_metrics(path: Path = PRICES) -> dict:
    """The published validation numbers, as stored in the price table's payload."""
    v = json.loads(re.sub(r"^window\.PRICES = |;\s*$", "", path.read_text(encoding="utf-8")))["validation"]
    h, b = v["holdout"], v["h2_2025"]
    return {"holdout_2026_loss_ratio": h["v1"]["loss_ratio"], "holdout_2026_loss_ratio_lo": h["v1"]["lo"],
            "holdout_2026_loss_ratio_hi": h["v1"]["hi"], "holdout_2026_connections": float(h["connections"]),
            "h2_2025_loss_ratio": b["v1"]["loss_ratio"], "target_loss_ratio": v["target"]}


def _pyfunc_class():
    import mlflow.pyfunc

    class PMiss(mlflow.pyfunc.PythonModel):
        """Calibrated P(miss) for rows with the nine model features (hub and carrier as airport and airline codes)."""

        def load_context(self, context):
            import joblib
            self.bundle = joblib.load(context.artifacts["bundle"])

        def predict(self, context, model_input, params=None):
            b = self.bundle
            X = model_input[b["features"]].copy()
            for col, levels in b["cats"].items():
                X[col] = X[col].map({lvl: i for i, lvl in enumerate(levels)}).fillna(-1).astype("int16")
            return b["isotonic"].predict(b["gbm"].predict_proba(X)[:, 1])

    return PMiss


def signature():
    from mlflow.models import ModelSignature
    from mlflow.types import ColSpec, Schema
    types = {"hub": "string", "carrier": "string", "in_delay_mean": "double", "in_late15": "double", "in_cancel": "double"}
    return ModelSignature(inputs=Schema([ColSpec(types.get(f, "long"), f) for f in FEATURES]),
                          outputs=Schema([ColSpec("double", "p_miss")]))


def register(name: str, model: Path = MODEL) -> dict:
    import mlflow
    from mlflow import MlflowClient

    digest = sha256(model)
    client = MlflowClient()
    # Unity Catalog's search returns versions without their tags, so each one is read again by its number
    found = [client.get_model_version(name, v.version) for v in client.search_model_versions(f"name='{name}'")]
    existing = [v for v in found if v.tags.get("artifact_sha256") == digest]
    if existing:
        version = max(existing, key=lambda v: int(v.version)).version
    else:
        if mlflow.get_tracking_uri().startswith("databricks"):
            mlflow.set_experiment(EXPERIMENT)
        with mlflow.start_run(run_name=f"register frozen v1 {digest[:12]}"):
            mlflow.log_params({"artifact_sha256": digest, "training_window": TRAINING_WINDOW,
                               "features": ",".join(FEATURES), "source_file": "models/pmiss.joblib"})
            mlflow.log_metrics(validation_metrics())
            info = mlflow.pyfunc.log_model(name="model", python_model=_pyfunc_class()(), artifacts={"bundle": str(model)},
                                           signature=signature(), pip_requirements=PIP_REQUIREMENTS,
                                           registered_model_name=name)
        version = str(info.registered_model_version)
        client.set_model_version_tag(name, version, "artifact_sha256", digest)
        client.set_model_version_tag(name, version, "training_window", TRAINING_WINDOW)
    client.set_registered_model_alias(name, ALIAS, version)
    return {"registry_name": name, "version": str(version), "alias": ALIAS, "artifact_sha256": digest}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--name", required=True, help="registered model name, <catalog>.<schema>.missed_connection_pmiss on Unity Catalog")
    print(json.dumps(register(p.parse_args(argv).name)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
