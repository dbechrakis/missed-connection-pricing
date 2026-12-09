# How a release reaches production

A version tag is the only way a new image reaches the live API. The tag starts one workflow, `.github/workflows/release.yml`. It proves the model in the registry is the frozen model, builds and checks the image, publishes it, deploys it, and checks the live URL.

```mermaid
flowchart LR
    tag["git tag v*"] --> rel["release.yml<br/>(GitHub Actions)"]
    reg[("MLflow registry<br/>Databricks Unity Catalog<br/>@champion")] -- "download, SHA-256 must equal<br/>models/pmiss.joblib" --> rel
    rel -- "build, container checks,<br/>push :tag and :latest" --> ghcr[("ghcr.io<br/>public image")]
    rel -- "OIDC, environment production,<br/>az containerapp update" --> aca["Azure Container Apps<br/>missed-connection-api<br/>scale 0 to 1"]
    ghcr -- "pull" --> aca
    rel -- "smoke test: /health must report<br/>the model hash and version" --> aca
```

## The steps

1. **Tag.** Pushing a tag such as `v1.0.0` starts the workflow. Pushes to branches only run CI.
2. **Registry.** `scripts/fetch_champion.py` downloads the model that the alias `@champion` points to. The release stops unless the file's SHA-256 matches the registry's own record and `models/pmiss.joblib`, whose hash VALIDATION.md freezes. It writes `serving/model_version.json` with the registry name, version and hash.
3. **Image.** The image is built with that file inside and labelled with the tag and the model version. The same container checks as CI run on it: non-root, read-only, every answer equal to the code's.
4. **ghcr.io.** The image is pushed with the tag and as `latest`. The package is public, so Azure pulls it without credentials.
5. **Deploy.** The deploy job runs in the GitHub environment `production`, which accepts only `v*` tags. It signs in to Azure with OIDC: GitHub issues a short-lived token, and Entra trusts it through a federated credential for that environment. There is no Azure secret anywhere. The identity holds the Contributor role on this one container app and nothing else.
6. **Smoke test.** The job polls the live `/health` until it reports the released model's hash and registry version, then asks for one live quote. If that never happens, the release fails.

## What runs where

| Piece | Where | Set up by |
| --- | --- | --- |
| Model registry | Databricks Free Edition, Unity Catalog | `scripts/register_model.py`, run by the Register model workflow |
| Image | ghcr.io, public | the release workflow (or the manual Image workflow) |
| API | Azure Container Apps, consumption plan, environment shared with the hotel API | `deploy/azure/setup.sh`, run once |
| Deploy identity | Entra app registration with federated credentials | `deploy/azure/setup-oidc.sh`, run once |
| Secrets | GitHub: `DATABRICKS_HOST`, `DATABRICKS_TOKEN`. Azure IDs are variables, not secrets | by hand |
