# GitHub Actions CI/CD

SupplyBeacon already has a quality workflow at
`.github/workflows/supplybeacon-quality.yml`. It runs the Python 3.13 backend
suite and the frontend TypeScript/production build on pushes and pull requests.
Do not add a second copy of those checks.

The production deployment workflow is
`.github/workflows/supplybeacon-deploy.yml`. It listens for a completed
`SupplyBeacon quality checks` run on `main` and deploys only when that run
concludes successfully. It checks out the exact commit that passed CI.

## Configure GitHub repository secrets

Open **GitHub → SupplyBeacon → Settings → Secrets and variables → Actions**
and add the following repository secrets:

| Secret | Where to get it | Used for |
| --- | --- | --- |
| `VERCEL_TOKEN` | Vercel account settings → Tokens | Authenticate Vercel CLI |
| `VERCEL_ORG_ID` | Vercel project settings / `.vercel/project.json` → `orgId` | Select the Vercel account/team |
| `VERCEL_PROJECT_ID` | Vercel project settings / `.vercel/project.json` → `projectId` | Select the SupplyBeacon frontend project |
| `RAILWAY_DEPLOY_HOOK_URL` | Railway → SupplyBeacon backend service → Settings → Deploy Hooks | Trigger the backend deployment |

The Vercel project must use `frontend` as its Root Directory and the existing
Vite build configuration. The workflow runs the Vercel production build and
deploys its prebuilt output. It does not expose credentials to frontend build
variables.

The Railway deploy hook must belong to the existing SupplyBeacon API service
that uses the repository-root `Dockerfile`, the persistent volume, and the
runtime settings documented in [RAILWAY.md](RAILWAY.md). Do not create a second
Railway service just for this workflow.

## Important deployment behavior

- Pull requests and non-main branches run CI only; they never deploy.
- A failed backend or frontend check prevents the deployment workflow from
  deploying either service.
- Vercel and Railway deployment steps are skipped with a visible notice until
  their respective secrets are configured. Missing deployment credentials do
  not block CI.
- Railway deploy hooks trigger deployment asynchronously. Confirm the actual
  Railway deployment and `/health` status in Railway after the workflow.
- If Vercel or Railway Git auto-deploy is already enabled for the same branch,
  disable that duplicate trigger before relying on this gated workflow; otherwise
  the platform may deploy independently of GitHub Actions before CI completes.
- The workflow never changes application code, data, environment variables,
  database contents, or persistent-volume contents.

## First rollout checklist

1. Configure the four repository secrets.
2. Confirm the Vercel Root Directory is `frontend`.
3. Confirm the Railway hook targets the existing API service and that its
   persistent volume and environment variables are already configured.
4. Disable duplicate direct Git auto-deploy triggers if present.
5. Merge the CI/CD workflow changes into `main`.
6. Push a normal application change to `main`; wait for quality checks to pass,
   then verify both platform deployments.

The workflow intentionally does not bypass failing tests to force a release.
