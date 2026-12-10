# GitHub Actions CI/CD

SupplyBeacon already has a quality workflow at
`.github/workflows/supplybeacon-quality.yml`. It runs the Python 3.13 backend
suite and the frontend TypeScript/production build on pushes and pull requests.
Do not add a second copy of those checks.

The production deployment workflow is
`.github/workflows/supplybeacon-deploy.yml`. It listens for a completed
`SupplyBeacon quality checks` run on `main` and deploys only when that run
concludes successfully. Both platform jobs deploy the exact commit SHA that
passed CI, not whichever commit happens to be newest when a deployment starts.

## Configure GitHub repository secrets

Open **GitHub → SupplyBeacon → Settings → Secrets and variables → Actions**
and add these repository secrets:

| Secret | Where to get it | Used for |
| --- | --- | --- |
| `VERCEL_TOKEN` | Vercel account settings → Tokens | Authenticate Vercel CLI |
| `VERCEL_ORG_ID` | Vercel project settings / `.vercel/project.json` → `orgId` | Select the Vercel account/team |
| `VERCEL_PROJECT_ID` | Vercel project settings / `.vercel/project.json` → `projectId` | Select the SupplyBeacon frontend project |
| `RENDER_DEPLOY_HOOK_URL` | Render → `supplybeacon-api` → Settings → Deploy Hook | Trigger the backend deployment |

Create the Render hook on the existing **supplybeacon-api** Web Service:
[Open the Render service](https://dashboard.render.com/web/srv-dba7eqlg1s2s73b2qb9g).
Copy its Deploy Hook URL directly into the GitHub secret. Treat this URL as
a password; do not commit it or paste it into source code.

## Platform configuration

### Vercel frontend

The existing Vercel project is `supply-beacon` and its Root Directory must
remain `frontend`. Keep the Vite build configuration. The workflow runs the
Vercel production build and deploys its prebuilt output. It does not expose
credentials to frontend build variables.

Vercel's Git integration can independently create production deployments
when `main` receives a push. To make GitHub Actions the only production
release gate, disable or restrict direct Git production deployments only
after the three Vercel secrets above are configured and a successful
GitHub Actions deployment has been verified. Otherwise, leave the existing
integration unchanged; the Vercel Git deployment may run independently of
the gated workflow.

### Render backend

The hook must belong to the existing **supplybeacon-api** service, not a
newly created service. Its Git repository is this repository, branch is
`main`, Root Directory is the repository root, Dockerfile is `Dockerfile`,
and health check path is `/health`. Its deploy trigger is currently off,
which is appropriate when deploying through the gated hook.

The hook is invoked with `ref=<tested commit SHA>`, so Render builds the same
commit that passed CI. The existing runtime configuration is documented in
[RENDER.md](RENDER.md). In particular, the service requires one persistent
Render disk mounted at `/var/data`, one instance, and the configured
persistent data/archive paths. Verify that disk is attached and mounted
before deploying; environment-variable names alone do not prove persistence
is available.

## Important deployment behavior

- Pull requests and non-main branches run CI only; they never deploy.
- A failed backend or frontend check prevents the deployment workflow from
  triggering either production deployment.
- Vercel and Render deployment steps are skipped with a visible notice until
  their respective secrets are configured. Missing deployment credentials do
  not block CI.
- Render deploy hooks start deployments asynchronously. Confirm the actual
  Render deploy reaches **Live** and that `/health` responds after the workflow.
- Keep Render's direct Git auto-deploy disabled when using this hook.
- The workflow never changes application code, runtime environment variables,
  database contents, or persistent-volume contents.

## First rollout checklist

1. Add the three Vercel secrets and the Render deploy-hook secret.
2. Confirm Vercel Root Directory is `frontend`.
3. Confirm the Render hook targets the existing API service and its persistent
   disk/runtime settings are correct.
4. Decide whether to keep Vercel's independent Git production deployments or
   restrict production to the gated GitHub Actions workflow.
5. Merge the CI/CD update into `main`.
6. Verify CI passes, then verify the Vercel production deployment and Render
   backend deployment correspond to the same commit.

The workflow intentionally does not bypass failing tests to force a release.
