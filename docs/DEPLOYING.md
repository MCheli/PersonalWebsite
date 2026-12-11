# Deploying markcheli.com

Two Deployments on the 83RR PowerEdge's single-node k3s cluster, kept by Argo CD from the private GitOps repo [MCheli/homelab-k8s](https://github.com/MCheli/homelab-k8s) (`apps/personal-website/`, `apps/flask-api/`, and their Applications in `argocd/applications/`). Nothing is deployed by hand: a merge to `main` here is the deploy. Until 2026-12-07 the site ran under Docker Compose with Watchtower; both are retired (the Compose definitions in MCheli/83rr-poweredge are stopped rollback copies).

## The path

1. Merge a PR to `main`. `.github/workflows/docker-publish.yml` runs the `test` job (the `make pre-commit` list) and the screenshot tour.
2. `build-frontend` and `build-api` build the images from the repo root (so `content/` is copied into both) and push `ghcr.io/mcheli/personal-website` and `ghcr.io/mcheli/flask-api`, each tagged `latest` and the short commit SHA.
3. Argo CD Image Updater (one `ImageUpdater` per app, in the same file as the Application) follows the digest behind `:latest`. Within about two minutes of the push it sees the new digest and writes it into the Application (`spec.source.kustomize.images`; write-back method `argocd`, so no commit lands in homelab-k8s).
4. Argo CD syncs the Application (automated, prune, selfHeal) and the Deployment rolls: `maxUnavailable: 0, maxSurge: 1`, so the new pod must pass its readiness probe before the old one goes, and a 10 s `preStop` sleep keeps the old pod serving until the Service has dropped it. A rollout costs no downtime.

Rough time from merge to live: the CI run (about 10 minutes) plus a couple of minutes for Image Updater and the rollout.

PRs build both images without pushing and smoke-test them (healthy, slim, static assets and content endpoints served). Fridays 08:00 UTC the images rebuild on freshly pulled base images, so OS fixes land without a code change; Image Updater rolls them out like any other push.

## What runs

| Deployment (namespace = name) | Image | Environment | Probes |
|---|---|---|---|
| `personal-website` | `ghcr.io/mcheli/personal-website` (digest) | `NODE_ENV=production`, `NUXT_PUBLIC_API_BASE=/api` | readiness + liveness `GET /` on :3000 |
| `flask-api` | `ghcr.io/mcheli/flask-api` (digest) | `FLASK_ENV=production`, `NTFY_URL=https://ntfy.markcheli.com`, `NTFY_TOPIC=homelab`; `OPENWEATHER_API_KEY` and `NTFY_PUBLISH_TOKEN` from the Secret `flask-api-env` (created on the server, never in git) | readiness + liveness `GET /health` on :5000 |

One replica each, non-root (`nuxtjs` uid 1001 / `appuser` uid 1000), all capabilities dropped, no service-account token. Each has a NodePort Service (30100 and 30101; the port table is `docs/ports.md` in homelab-k8s).

The edge is the same NGINX as before, now a pod in the cluster (homelab-k8s `apps/edge/conf.d/production.conf`, hostPorts 80/443): `www.markcheli.com` → personal-website, `www.markcheli.com/api/` and `flask.markcheli.com` → flask-api, `markcheli.com` redirects to `www`. Cloudflare sits in front and terminates TLS at the edge with origin certificates on NGINX. Because `/api/` is same-origin, the frontend's default `apiBase` is the relative `/api`.

Images run as non-root, carry no curl or npm, and copy `content/` in place of the dev symlink. The frontend image serves `.output/public` through Nitro itself.

## Rolling back

Two ways, depending on how fast it has to be.

**Revert the PR (the normal way).** Open a revert PR on GitHub, let CI pass, merge. CI pushes a new `:latest` built from the reverted code and Image Updater rolls it out like any other deploy. Nothing on the server needs touching and nothing has to be undone afterwards.

**Argo CD rollback (when the site is down and CI would take too long).** Roll the Application back to its previous sync: the Argo CD UI (History and Rollback on `personal-website` or `flask-api`), `argocd app rollback <app> <history-id>`, or the homelab control page's rollback action (claude.ai "83rr control" connector, `control_rollback`). Argo CD only rolls back an Application with automated sync turned off, so the rollback leaves auto-sync off; while it is off, Image Updater still records new digests but nothing rolls out. Once a fixed build is on `:latest`, turn auto-sync back on (UI, `argocd app set <app> --sync-policy automated --self-heal --auto-prune`, or `control_resume_autosync`) and Argo CD rolls forward to it.

Do not edit the Deployment with `kubectl` to change the image: selfHeal puts it back within seconds.

Every build is also tagged with its short commit SHA on ghcr.io, so the image behind any past deploy is still there.

## After a deploy

```bash
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' https://markcheli.com/   # 301 to www
curl -fsS https://www.markcheli.com/ | grep -o '<title>[^<]*'
curl -fsS https://flask.markcheli.com/health
curl -fsS https://flask.markcheli.com/resume | head -c 200
```

On the server (read-only): `kubectl -n personal-website get pods` and `kubectl -n flask-api get pods` (Ready 1/1, a fresh age), `kubectl -n personal-website get deploy personal-website -o jsonpath='{.spec.template.spec.containers[0].image}'` for the digest that runs. The Argo CD UI shows the same per Application, with Image Updater's last write. Uptime Kuma probes both public URLs through the edge and alerts to ntfy.

The Monday `catalog-drift` CI job keeps checking that the public URLs in `content/` answer. Whether `content/services.json` still matches what Argo CD deploys is `make catalog-check` with a local homelab-k8s checkout, which CI cannot read; the Mac mini runs it daily (`scripts/catalog_check_daily.sh`, below).

## Daily catalog check on the Mac mini

`scripts/catalog_check_daily.sh` pulls `~/repos/homelab-k8s` and `~/repos/PersonalWebsite` (`--ff-only`), runs `scripts/check_catalog.py --require-inventory --no-urls` against the checkout, and sends one ntfy alert (topic `homelab`, priority 3) only when it finds drift or cannot run. The LaunchAgent `com.markcheli.personalwebsite-catalog-check` in `~/Library/LaunchAgents` runs it every morning; its log is `~/Library/Logs/personalwebsite-catalog-check.log`. The ntfy token comes from 1Password through `agent-op` at run time and is never written down.

```bash
launchctl kickstart -p gui/$(id -u)/com.markcheli.personalwebsite-catalog-check   # run it now
tail -n 40 ~/Library/Logs/personalwebsite-catalog-check.log
```
