# Runbook: bootstrap and operate the deployment

For the owner. Context: [ADR-0009](../adr/0009-infrastructure-as-code.md), [spec](../changes/69-infra-ci-deploy/spec.md), [plan](../changes/69-infra-ci-deploy/plan.md). Replace `<…>` with your own values. **Never commit them:** this repository is public, and so are its CI logs.

> The commands below were written from the documentation and have not been run against a real project. Whoever runs a step first fixes the text here in the same PR.

## Order matters

Merging the PR that adds the workflows triggers `deploy.yml` before anything exists. It ends green with the notice "bootstrap not done, see docs/runbooks/bootstrap.md" and does nothing (all variables empty). When all steps below are done, re-run it (step 8). If only some variables are set, the workflows fail on purpose and name the empty ones.

## One-time steps

### 1. Project and billing

```bash
gcloud projects create job-finder-<suffix> --name="job-finder"
gcloud billing projects link job-finder-<suffix> --billing-account=<billing-account-id>
gcloud config set project job-finder-<suffix>
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com
```

Terraform enables the other APIs itself, but it needs these two first. Use region `us-central1` for everything.

### 2. Firebase terms

In the [Firebase console](https://console.firebase.google.com) choose *Add project* and select `job-finder-<suffix>`. This accepts the Firebase terms; Terraform links the project afterwards. Do not enable Analytics.

### 3. Apply the platform layer (Cloud Shell)

Cloud Shell is already signed in as you and has `gcloud`, so no key exists anywhere. It has no Terraform: install the pinned version with the repo's script, which checks the SHA256 pinned in `infra/.terraform-sha256`. The home folder persists, so this is done once.

```bash
git clone https://github.com/ArtemenkoAndrii/job-assistant.git
cd job-assistant/infra/platform
mkdir -p ~/bin && ../../.devcontainer/install-terraform.sh ~/bin && export PATH=~/bin:$PATH
cp terraform.tfvars.example terraform.tfvars   # edit: project, billing account, your Google account, bucket names
# The state bucket does not exist yet, so the first apply uses local state. `-backend=false` is not
# enough for plan/apply; a git-ignored override file switches the backend to local for now.
printf 'terraform {\n  backend "local" {}\n}\n' > backend_override.tf
terraform init -reconfigure
terraform plan
terraform apply
```

If the first apply fails because an API was not enabled yet, or a just-created custom role "does not exist in the resource's hierarchy" (IAM changes take a minute or two to propagate), wait two minutes and apply again; Terraform only creates what is missing. The six Firestore TTL fields take several minutes each: do not interrupt. The budget API is called with your user credentials; the provider block already sets `user_project_override` and `billing_project`.

Then move the state into the bucket Terraform just created, and re-initialise:

```bash
terraform output state_bucket
rm backend_override.tf
terraform init -migrate-state -backend-config="bucket=<state-bucket>"   # answer yes
terraform plan                                                          # expect: No changes
rm -f terraform.tfstate terraform.tfstate.backup terraform.tfvars
rm -rf .terraform
```

Nothing should stay in the Cloud Shell home: the state is remote, and `terraform.tfvars` holds your email and billing account. For later platform runs, recreate `terraform.tfvars` and `terraform init -backend-config="bucket=<state-bucket>"`, then delete it again.

Keep the outputs for step 6: `terraform output`.

### 4. IAP OAuth client (before the first deploy)

IAP is switched on for `jobfinder-web` by the app layer, so the OAuth client must exist first.

1. Console → *Google Auth Platform* (OAuth consent screen): app name `Job Finder`, your email as support contact, audience **External**. Leave the publishing status **Testing** and add your Google account under *Audience → Test users*. *Publish app* (In production) needs a homepage and privacy-policy URL on a verified domain, which a one-user app does not need; IAP's browser session does not use the 7-day refresh tokens that Testing limits.
2. *Clients* → *Create client* → type *Web application*. Add the authorised redirect URI `https://iap.googleapis.com/v1/oauth/clientIds/<CLIENT_ID>:handleRedirect` (edit the client after creation, when the ID is known).
3. Attach the client to IAP at project level. The client secret stays with IAP: it never goes into Terraform, state or the repo.

```bash
cat > "$HOME/iap-settings.yaml" <<'YAML'
access_settings:
  oauth_settings:
    client_id: <CLIENT_ID>
    client_secret: <CLIENT_SECRET>
YAML
gcloud iap settings set "$HOME/iap-settings.yaml" --project=job-finder-<suffix>
rm "$HOME/iap-settings.yaml"
```

The owner's IAP access (`roles/iap.httpsResourceAccessor`) and the IAP service agent are already created by the platform layer.

### 5. Secret values

The platform layer creates six empty secrets. Add a value only when a slice needs it, with `gcloud`, so it never passes through the repo, CI or any state:

```bash
printf '%s' '<value>' | gcloud secrets versions add <secret-id> --data-file=- --project=job-finder-<suffix>
```

| Secret | Value | Needed from |
|---|---|---|
| `owner-email` | your Google account, lower case | #70 (the app's owner check) |
| `a1-url` | The A-1 endpoint URL (ends with `/mcp`). The hostname stays out of the repo, Terraform and CI logs | #71 (the A-1 check) |
| `a1-client-id`, `a1-client-secret` | A-1 service token (Cloudflare Access) | #71 (the A-1 check) |
| `openai-api-key` | OpenAI API key | the first LLM step |
| `email-sender` | JSON `{"client_id": "…", "client_secret": "…", "refresh_token": "…", "sender": "<the dedicated Gmail address>"}` (ADR-0010) | #71 (the test email) |

The worker reads `a1-url`, `a1-client-id`, `a1-client-secret` and `email-sender` through the Secret Manager API when a run needs them; no Cloud Run resource references them, so the deploy does not wait for these values. Until a value exists, the matching check on the Settings page reports *not configured*.

**Order after the merge of #71** (the platform change is in that PR, so it cannot be applied before the merge): merge, then re-run step 3 from `main` (the new `a1-url` container and the index viewer custom role for `app-plan`), then add the values above, then press "Check A-1" and "Send test email" on the Settings page. Until `indexViewer` is applied, `app-plan` and drift runs fail with permission denied on the new Firestore indexes.

#### The `email-sender` value (ADR-0010)

Done once, in a private browser window signed in as the **dedicated sender account** (never your own account):

1. Create the Gmail account, turn on 2-step verification and add a recovery phone or backup codes (Google may ask to verify with a passkey otherwise).
2. Open the Personal mode onboarding page `https://console.cloud.google.com/auth/overview/personal`. The usual consent-screen wizard offers only Internal and External, and a project's user type cannot be changed later, so do not create the client there. The page creates a project `personal-mode-app` (a new one each time it is opened: use one and shut the others down) and a client. Choose **Web application**; copy the client ID and secret at once (the secret is shown only once).
3. In **that** project: *APIs & Services → Library → Gmail API → Enable*. Without it the test email fails with "Gmail could not send the message". The client ID starts with the project number, which tells you which project holds it.
4. On the client, add the redirect URI `https://developers.google.com/oauthplayground`.
5. In the OAuth Playground: gear icon → **Use your own OAuth credentials** (client ID and secret; without them the token is issued to the Playground's client and revoked after 24 h) → scope `https://www.googleapis.com/auth/gmail.send` → *Authorize APIs* as the sender → *Exchange authorization code for tokens* → copy the refresh token.
6. Add the JSON without it touching the shell history:

```bash
python3 -c '
import getpass, json, sys
d = {k: getpass.getpass(k + ": ") for k in ("client_id", "client_secret", "refresh_token", "sender")}
sys.stdout.write(json.dumps(d))
' | gcloud secrets versions add email-sender --data-file=- --project=job-finder-<suffix>
```

7. Press "Send test email" on Settings; mark the first message *not spam* if needed. Rename the project to `jobfinder-mail` so its purpose stays clear.

For the other secrets, `read -rsp` keeps the value off the screen and out of the history:

```bash
add() { read -rsp "$1: " v; echo; printf '%s' "$v" | gcloud secrets versions add "$1" --data-file=- --project=job-finder-<suffix>; unset v; }
add a1-url; add a1-client-id; add a1-client-secret
```

Rotation (NFR-S5): add a new version, then destroy the old one, so the free six active versions are not exceeded.

### 6. GitHub: two Environments and their variables

Two Environments, both without secrets. They hold only non-secret identifiers (ADR-0009):

| Environment | Used by | Deployment branches |
|---|---|---|
| `production` | `deploy.yml` | **Selected branches: `main` only** |
| `plan` | `app-plan.yml`, `drift.yml` | no restriction (pull requests from any branch must read it) |

Create both under *Settings → Environments → New environment*; for `production` choose *Deployment branches and tags → Selected branches* and add `main`. No reviewers are needed.

Variables of each Environment (same names, so the workflows read them the same way). Values come from `terraform output` in step 3:

| Variable | Value | `production` | `plan` |
|---|---|---|---|
| `GCP_PROJECT_ID` | `job-finder-<suffix>` | yes | yes |
| `GCP_PROJECT_NUMBER` | `terraform output project_number` | yes | yes |
| `GCP_WIF_PROVIDER` | `terraform output wif_provider` | yes | yes |
| `GCP_STATE_BUCKET` | `terraform output state_bucket` | yes | yes |
| `GCP_IMAGE_REPOSITORY` | `terraform output image_repository` | yes | yes |
| `GCP_DEPLOYER_SA` | `terraform output deployer_service_account` | **yes** | no |
| `GCP_APP_PLAN_SA` | `terraform output app_plan_service_account` | no | **yes** |
| `FILES_BUCKET` | the `files_bucket` value of `infra/platform` (profile files, #26) | yes | yes |

Each Environment holds the six variables above and `FILES_BUCKET`; `plan` never gets the deployer account, `production` never the plan account.

```bash
gh variable set GCP_PROJECT_ID --env production --body "<value>"   # repeat for each row; then the same with --env plan
```

Set all seven of an Environment in one sitting: with some set and some empty, the workflows that use it fail on purpose and name the empty ones. With all empty they end green with "bootstrap not done".

### 7. Check the guardrails (optional but recommended)

```bash
gcloud iam workload-identity-pools providers describe github-actions --workload-identity-pool=github --location=global --project=job-finder-<suffix>
gcloud iam service-accounts get-iam-policy deployer@job-finder-<suffix>.iam.gserviceaccount.com --project=job-finder-<suffix>
```

Expected: the provider's attribute condition names the numeric owner and repository IDs; `deployer` can be used only by the `deploy.yml@refs/heads/main` `push` principal. Paste both outputs into the PR as evidence (AC2, AC6). They contain no secret.

### 8. First deploy: re-run the workflow

```bash
gh run list --workflow deploy.yml --limit 1
gh run rerun <run-id>
```

A re-run keeps the `push` event and the `main` ref, so WIF accepts `deployer`. The run builds and pushes the image, applies `infra/app` with the image digest, and waits until the new revision is Ready (Cloud Run's startup probe on `/health`). It does not call `/health` itself: the service is behind IAP.

### 9. Check by hand

Open the service URL (`gcloud run services describe jobfinder-web --region us-central1 --format='value(status.url)'`) at `/health` in a browser signed in as the owner. Expected: `{"status":"ok","version":"…"}`. A different Google account, or none, must be stopped by IAP.

## Measurements (AC15, AC16, AC19)

- **Cold start:** wait until the service has had no request for 15 minutes (it scales to zero), then open `/health` once. Read the time from *Cloud Run → jobfinder-web → Metrics → Container startup latency* and from the request log (`httpRequest.latency`). Target ≤ 10 s (NFR-A1).
- **Image size:** `gcloud artifacts docker images list us-central1-docker.pkg.dev/job-finder-<suffix>/jobfinder --include-tags --format='table(package,version,metadata.imageSizeBytes)'`.
- **Worker:** `gcloud run jobs execute jobfinder-worker --region us-central1 --wait` exits 0; after two hours the execution list shows one per hour at minute 30, all succeeded.

Record the values in `docs/changes/69-infra-ci-deploy/plan.md` → Proof.

## Operating

- **App changes** go through a PR; merging to `main` runs `deploy.yml`. PRs that touch `apps/**` or `infra/app/**` get a read-only plan from `app-plan.yml`.
- **Drift:** `drift.yml` runs weekly (and by hand: *Actions → drift → Run workflow*) and fails on any difference in the app layer.
- **Platform changes** go through a PR and your apply in Cloud Shell, as in step 3 (init with the bucket, plan, apply, delete the local files). Run `terraform plan` of the platform layer **once a month** and after every platform change; it must say *No changes*. CI does not do this, because it would need read access to IAM, data and billing (recorded exception to NFR-M3).
- **Rollback to a previous image** (the registry keeps the last three): find the digest with the `gcloud artifacts docker images list` command above, then in Cloud Shell:

  ```bash
  cd job-assistant/infra/app
  terraform init -backend-config="bucket=<state-bucket>"
  terraform apply -var project_id=job-finder-<suffix> -var project_number=<project-number> \
    -var image=us-central1-docker.pkg.dev/job-finder-<suffix>/jobfinder/jobfinder@sha256:<digest>
  ```

  Then fix the cause on `main`; the next deploy replaces the rollback.
- **Budget:** alerts go to you at 50%, 90% and 100% of $5 a month (NFR-C1).
