"""Download the @champion model from the registry, check it is the frozen file, and record which version is served.

    MLFLOW_TRACKING_URI=databricks MLFLOW_REGISTRY_URI=databricks-uc \
        python scripts/fetch_champion.py --name workspace.models.missed_connection_pmiss

The release workflow runs this before it builds the image. It fails (exit 1) unless the downloaded artefact's SHA-256
equals both the registry's own record and models/pmiss.joblib, the file whose hash VALIDATION.md freezes. Only then it
writes serving/model_version.json (name, version, alias, hash), which the image carries and every live quote reports.
The image serves the repository's copy, which the check has just proved identical to the registered one.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from register_model import ALIAS, MODEL, sha256

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "serving" / "model_version.json"


class ChampionMismatch(RuntimeError):
    pass


def fetch(name: str, frozen: Path = MODEL, out: Path = OUT) -> dict:
    import mlflow
    from mlflow import MlflowClient

    mv = MlflowClient().get_model_version_by_alias(name, ALIAS)
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(mlflow.artifacts.download_artifacts(artifact_uri=f"models:/{name}@{ALIAS}", dst_path=tmp))
        files = [p for p in (local / "artifacts").rglob("*") if p.is_file()]
        if len(files) != 1:
            raise ChampionMismatch(f"expected one artefact in the registered model, found {[p.name for p in files]}")
        got = sha256(files[0])
    want = sha256(frozen)
    if got != want or mv.tags.get("artifact_sha256") != want:
        raise ChampionMismatch(f"@{ALIAS} is version {mv.version} with SHA-256 {got} (tag {mv.tags.get('artifact_sha256')}), "
                               f"but the frozen file is {want}")
    record = {"registry_name": name, "version": str(mv.version), "alias": ALIAS, "artifact_sha256": got, "source": "registry"}
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--name", required=True)
    try:
        print(json.dumps(fetch(p.parse_args(argv).name)))
    except ChampionMismatch as e:
        print(f"refusing to release: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
