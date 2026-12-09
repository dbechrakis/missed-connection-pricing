# Interview notes: the model in production

These notes explain how the pricing model went from a frozen file to a live endpoint in the cloud. Each phase says what was built, why, what was rejected, and the questions an interviewer is likely to ask. The research itself is in the README and VALIDATION.md and is not repeated here.

## Phase 1: the live model API

### What was built

- `GET /v2/quote-live` in `src/mcp/api.py`. It takes a hub, an optional airline, the scheduled connection time in minutes and what happens if the connection is missed (`typical`, `same` day or `next` day). It returns the probability of a miss, the expected claim cost, the price, the decision and the model that produced them.
- `src/mcp/live.py` does the work. For each request it runs `predict_proba` on the frozen v1 model (`models/pmiss.joblib`), then applies the same isotonic calibration, probability floor, costs, target loss ratio and price cap as the price table.
- `serving/v1_reference.npz` holds 400 real development connections for each cell of the price table. `scripts/build_reference.py` built it once from the training data.
- Every request writes one JSON line to stdout with the path, the status and the latency. The uvicorn access log is off because it records client addresses.
- `GET /health` now also reports the SHA-256 of the served model, so a deployment can be checked from outside.
- `deploy/azure/setup.sh` creates the container app on Azure Container Apps. `.github/workflows/image.yml` builds the image, runs the container checks and pushes it to ghcr.io.

### Why the endpoint scores 400 connections and not one

The model has nine inputs: hub, airline, connection time, the hour the outbound flight leaves, the weekday, the hour the inbound flight lands, and three numbers that describe how late the inbound route ran in 2024. A request names only the first three. The other six differ from one connection to the next, and the price table is a passenger-weighted average over all of them.

So the endpoint keeps a sample of real connections from the same hub, airline and 15-minute bucket, gives each one the requested connection time, scores all of them with the model, and averages the prices. The sample was drawn with probability proportional to passenger weight, after sorting by risk, so it spreads over the whole range of risk in the cell.

This is an honest live prediction: the model runs on every request and the answer changes minute by minute inside a bucket. It is still a price for a typical connection in that cell, not for one named itinerary, and the response says so in its caveats.

The v1 model has no month feature. The endpoint therefore takes no month, rather than accept a parameter that changes nothing.

### How we know it agrees with the table

`tests/test_live.py` scores every cell of the table with each reference connection at its own scheduled time. That is what the table measures, so the two must agree. The test allows 0.001 on the probability of a miss, 2% on the price and 0.04 on the share of connections within the price cap. The remaining difference is the sampling error of 400 connections against the full cell. The decision may differ only where the table's share sits that close to the offer or refuse threshold.

At a specific minute the live price moves away from the bucket's average. That is the point of a live model. The table cannot show it.

The container check in CI (`scripts/check_container.py`) compares the running container's answers with the code's, for the original 750 table quotes and for the live endpoint, and checks the reported model hash.

### Choices and the alternatives rejected

| Choice | Rejected alternative | Why |
| --- | --- | --- |
| Score a fixed sample of real connections per cell | Ask the caller for all nine inputs | A traveller or a booking page does not know the inbound route's delay history. The sample keeps the request simple and the answer comparable with the table. |
| Score a fixed sample of real connections per cell | Score one "average" connection | The probability at the average inputs is not the average probability. The table would not be reproduced. |
| 400 connections per cell | Every connection in the cell | Some cells hold more than a hundred thousand connections. That is too slow on a quarter of a CPU and too large for the image. 400 keep the error inside the tolerances above. |
| Model and sample baked into the image | Download the model from the registry at start-up | No network call at runtime, nothing to fail on a cold start, and the image hash fixes what is served. |
| numpy matrix into the model | pandas DataFrame | pandas would add a large dependency to the image for one call. The columns and their order are the same, and the agreement test proves the numbers are. |
| JSON log line per request, no access log | uvicorn's access log | The access log writes the client's IP address. The JSON line holds path, status and latency only. |
| One uvicorn worker, at most one replica | Several workers | The service holds no shared state, and one process stays well inside 0.5 GiB. |
| No month input | Accept a month and ignore it | A parameter that changes nothing would mislead the caller. |

### Questions an interviewer might ask

1. **Is this really a live model, or a table lookup with extra steps?** The model's `predict_proba` runs on every request, on 400 feature rows built for that request. Change the connection time by one minute and the answer changes. What is fixed is the set of connections the price is averaged over, because the request does not name one itinerary.
2. **Why do the live answers not match the table exactly?** The table averages over every connection in a cell. The endpoint averages over a sample of 400. The test bounds the gap for every cell. At a specific minute the live answer differs further, by design, because the table only knows the bucket.
3. **How do you know the model in the container is the model you validated?** The model file's SHA-256 is recorded in VALIDATION.md. `/health` and `/model` report the hash of the file the container loaded, and the CI container check fails if they differ.
4. **What would you change to price one real itinerary?** Take the flight numbers, look up the outbound hour, the weekday and the inbound route's history from a schedule, and score that single row. That needs a schedule source at request time, which this project does not have.
5. **How fast is it?** Each request scores 400 rows with a gradient-boosted model on a quarter of a CPU. Every request logs its latency, so the answer comes from the log and not from a guess: run `scripts/check_container.py` against the live URL, then read the lines with `az containerapp logs show -n missed-connection-api -g hotel-api-rg --tail 300`. A cold start, the first call after the app scaled to zero, adds several seconds on top. That is the price of paying nothing while idle.

### Where it runs

The app is `missed-connection-api` in the resource group `hotel-api-rg`, inside the Container Apps environment `hotel-api-env` it shares with the hotel cancellation API. The environment has no log destination, because Log Analytics bills per gigabyte. The console stream still works while a replica runs. The region is germanywestcentral, because the Azure for Students policy allows only a few regions and refuses westeurope.

The Container Apps free grant is per subscription, so the two apps share it. At 0.25 vCPU and 0.5 GiB it covers about 200 hours of running time a month for both together, and an app with zero minimum replicas runs only while it serves requests. The image is public on ghcr.io, which is free, so Azure pulls it with no registry credentials. The cost is checked in Azure Cost Management, under Cost analysis for the subscription, and a budget alert warns at the first spend.

The first push to ghcr.io was refused with a bare `denied` before any layer uploaded. The same workflow passed when it was run again, with no change, so it was a transient registry error and not a permission problem. The useful lesson is to read the step that failed before changing settings.

## Phase 2: the registry and continuous delivery

### What was built

- `scripts/register_model.py` logs the frozen `models/pmiss.joblib` to an MLflow registry, byte for byte, with its SHA-256, the training window, the feature list and the published validation numbers. It registers it as `<catalog>.<schema>.missed_connection_pmiss` and points the alias `@champion` at it. Running it twice does not create a second version of the same file. The Register model workflow runs it with the Databricks secrets, so the token never sits on a laptop.
- `scripts/fetch_champion.py` downloads `@champion` and refuses to continue unless its hash equals the frozen file. It records the registry version in `serving/model_version.json`, which the image carries and every quote reports.
- `.github/workflows/release.yml` runs on a `v*` tag: registry check, image build, container checks, push to ghcr.io, deploy to Azure through OIDC, live smoke test. [`docs/architecture-cloud.md`](architecture-cloud.md) draws it.
- `deploy/azure/setup-oidc.sh` creates the Entra app registration, its federated credentials and the role assignment.
- Tests: `tests/test_registry.py` runs the whole registry round trip against a local MLflow store in its own CI job. `tests/test_release.py` checks the workflow and the setup script keep their guarantees.

### Choices and the alternatives rejected

| Choice | Rejected alternative | Why |
| --- | --- | --- |
| Register the frozen file as it is | Retrain and register the new fit | The model's value is that it was frozen before its tests. A retrained model would have no pre-registered result behind it. |
| Check the hash at release time | Trust the alias | An alias can be moved by anyone with registry access. The hash ties the deployed file to the one VALIDATION.md records. |
| Bake the model into the image | Load it from the registry at start-up | No registry token in Azure, no network call on a cold start, and the image alone says what is served. |
| MLflow kept out of `requirements.lock` | One environment for everything | The frozen models must load under the exact locked versions. MLflow brings its own dependencies, so it lives in `requirements-registry.txt` and its own CI job. |
| OIDC with a federated credential | A client secret in GitHub | Nothing to leak or rotate. The token lives for minutes and works only for this repository's production environment. |
| Subject on the `production` environment | Subjects on tag refs | Entra subjects allow no wildcards, so `refs/tags/v*` would need one credential per tag. The environment accepts only `v*` tags and gives one fixed subject. |
| Contributor on the container app only | Contributor on the resource group | The hotel API shares the resource group. This identity has no reason to touch it. |
| Release on a tag | Deploy every merge to main | A release is a decision. Most merges here change documents and research code, not the served model. |

### How the deploy path was tested before the registry existed

The OIDC login and the role scope were the risky parts. So they were tested on their own first. A throwaway tag ran a temporary workflow in the `production` environment that signed in through OIDC and ran `az containerapp update`. It passed with the role on the container app alone, and the tag was then deleted. The temporary workflow was never merged.

### Questions an interviewer might ask

1. **Why use a registry for a model you never retrain?** It gives one named place that says which model is the champion, with its lineage and validation numbers, and a release reads it instead of a path in the repository. When a retrained model comes, it becomes a new version and the alias moves after review. The release workflow does not change.
2. **What stops someone from deploying a different model?** Two checks. The release fails unless the champion's hash equals the frozen file. The smoke test fails unless the live `/health` reports that hash and version.
3. **How does GitHub get into Azure without a password?** GitHub signs a short-lived token that names the repository and the environment. Entra checks the signature and the subject against the federated credential, then issues an Azure token for the app registration. Nothing long-lived is stored.
4. **What did the OIDC setup teach you?** That GitHub's subject now names the owner and the repository by numeric ID as well as by name. The hotel API's first deploy failed on that. Here both forms are registered, and the environment avoids the wildcard problem of tags.
5. **What does it cost?** Nothing. The registry runs on Databricks Free Edition. The image is public on ghcr.io. The API runs inside the Container Apps free grant that it shares with the hotel API, and it scales to zero. GitHub Actions is free for a public repository. A budget alert would catch the first spend, and Cost analysis in the Azure portal shows it.
