#!/usr/bin/env python3
"""Catalog drift check: content/services.json against what Argo CD deploys on the homelab.

Two questions, answered by a machine instead of by Mark remembering:

1. Is the catalog still the current stack? Since 2026-12-07 every app on the R630 is a
   k3s workload deployed by Argo CD from MCheli/homelab-k8s (private), one Application
   per app in argocd/applications/. The check reads a local checkout of that repo
   (`--k8s PATH`, else $HOMELAB_K8S_DIR, else ~/repos/homelab-k8s): for each
   Application whose source is `apps/<dir>` it collects the Deployment, StatefulSet,
   DaemonSet and CloudNativePG Cluster names in the files the kustomization lists, and
   an Application installed from a Helm chart counts as one workload under its own name.
   The diff against the catalog:
     - a service's `name` must be a workload (or a container inside one, for a sidecar
       such as nginx-exporter), unless it lists its real ones in `containers: [...]`
       (empty list = not a workload, e.g. a repo entry or the kubelet's cAdvisor), or it
       is `external: true` (runs elsewhere, proxied by the R630);
     - every workload must appear in the catalog, except the ones in NOT_SHOWN: services
       that run on the R630 but are deliberately not listed on the site.
   The docker-compose files still in MCheli/83rr-poweredge are stopped rollback copies
   and are not read. Without a checkout (CI has no access to the private repo and no
   cluster credentials) this half is skipped with a warning, or fails with
   `--require-inventory`.
2. Do the public URLs still answer? HEAD then GET on every https url in
   services.json and projects.json (url, demo, repo), skipping `lanOnly: true`
   entries and categories and non-http values. 2xx/3xx/401/403 count as alive
   (Cloudflare Access and SSO front some of them); anything else, or a connection
   error, is dead. Two refinements, both narrow on purpose so real breakage still fails:
     - a service whose root is not a page (the Flask API answers 404 at `/`) sets
       `checkPath` (e.g. "/health") and that path is probed instead of the bare url;
     - the hosts in BOT_WALL_HOSTS (LinkedIn) answer every bot with 999 or 429 and
       never reveal whether the page exists, so only those two statuses count as
       alive there; a 404, a 5xx or a connection error from them still fails.

Usage:
  python scripts/check_catalog.py                       # inventory diff + URLs
  python scripts/check_catalog.py --no-urls             # inventory diff only
  python scripts/check_catalog.py --urls-warn-only      # URL failures warn, do not fail (PR CI)
  python scripts/check_catalog.py --k8s ~/repos/homelab-k8s
  python scripts/check_catalog.py --require-inventory   # fail when no checkout is found

Exit code 0 when everything matches, 1 on drift or dead URLs, 2 when the inventory
cannot be read (or is missing under --require-inventory).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

try:
    import yaml
except ImportError:  # pragma: no cover
    print("catalog: PyYAML is required (`make setup`, or `uv sync` in api/)", file=sys.stderr)
    sys.exit(2)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTENT_DIR = REPO_ROOT / "content"
DEFAULT_K8S_CHECKOUT = Path.home() / "repos" / "homelab-k8s"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Safari/537.36 markcheli-catalog-check/1.0"
)
ALIVE_STATUSES = {401, 403}
# Hosts that answer every non-browser request with a bot wall instead of the page. LinkedIn
# sends 999 (its own code) or 429 whether or not the profile exists, so those two statuses
# count as alive for these hosts only. Anything else from them (404, 5xx, connection error)
# is still dead. Keep the list short: each entry is a URL the check can only half-verify.
BOT_WALL_HOSTS = {"linkedin.com", "www.linkedin.com"}
BOT_WALL_STATUSES = {429, 999}
TIMEOUT = 10
# Workloads that run on the R630 but are deliberately left off the public site. Mark decided
# each one; add a name here only on his say-so, with the date. Everything else Argo CD
# deploys must be in content/services.json.
NOT_SHOWN: dict[str, str] = {
    "house-transcriber": "2026-11-22: indoor-camera speech to AI Context; private",
    # 2026-12-07: never in the compose files the check read before the k3s move, so never
    # on the site; kept off as they were until Mark decides otherwise.
    "basic-memory": "2026-12-07: notes MCP for the AI Context vault; private plumbing",
    "obsidian-sync-notes": "2026-12-07: Obsidian Sync client for the notes vault",
    "obsidian-sync-raw": "2026-12-07: Obsidian Sync client for the raw vault",
    "control-page": "2026-12-07: LAN status page",
    "control-actions": "2026-12-07: LAN status page actions",
    "registry": "2026-12-07: local registry for server-built images",
    "server-site-preview": "2026-12-07: preview of server.markcheli.com",
    "kube-state-metrics": "2026-12-07: cluster state for Prometheus",
    # 2026-12-17: proposed in the portfolio PR, pending Mark's yes on review (the merge is
    # the say-so): games.markcheli.com is still being built and its repo is private, so it
    # stays off the site until both change.
    "games-portal": "2026-12-17: games.markcheli.com; in progress, private repo",
    "games-portal-db": "2026-12-17: Postgres for the games portal; in progress",
}
WORKLOAD_KINDS = {"Deployment", "StatefulSet", "DaemonSet"}
CNPG_API = "postgresql.cnpg.io/"


# --- inventory (homelab-k8s) ----------------------------------------------------


@dataclass
class Inventory:
    workloads: set[str] = field(default_factory=set)  # each must be catalogued
    containers: set[str] = field(default_factory=set)  # a catalog name may match one


def _yaml_docs(path: Path) -> list[dict]:
    return [d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if isinstance(d, dict)]


def _manifest_files(app_dir: Path) -> list[Path]:
    """The files a kustomization lists (recursing into listed dirs), else every yaml."""
    kust = app_dir / "kustomization.yaml"
    if not kust.is_file():
        return sorted(p for p in app_dir.glob("*.y*ml"))
    files: list[Path] = []
    for doc in _yaml_docs(kust):
        for res in doc.get("resources") or []:
            target = app_dir / str(res)
            if target.is_dir():
                files.extend(_manifest_files(target))
            elif target.is_file():
                files.append(target)
    return files


def add_manifest(inv: Inventory, doc: dict) -> None:
    kind, name = doc.get("kind"), (doc.get("metadata") or {}).get("name")
    if not isinstance(name, str):
        return
    if kind in WORKLOAD_KINDS:
        inv.workloads.add(name)
        pod = ((doc.get("spec") or {}).get("template") or {}).get("spec") or {}
        for key in ("containers", "initContainers"):
            for c in pod.get(key) or []:
                if isinstance(c, dict) and isinstance(c.get("name"), str):
                    inv.containers.add(c["name"])
    elif kind == "Cluster" and str(doc.get("apiVersion", "")).startswith(CNPG_API):
        inv.workloads.add(name)


def read_inventory(checkout: Path) -> Inventory:
    """Workloads of every Argo CD Application in a homelab-k8s checkout."""
    apps_dir = checkout / "argocd" / "applications"
    if not apps_dir.is_dir():
        raise FileNotFoundError(f"{apps_dir} is not a directory")
    inv = Inventory()
    for app_file in sorted(apps_dir.glob("*.y*ml")):
        for app in _yaml_docs(app_file):
            if app.get("kind") != "Application":
                continue
            spec = app.get("spec") or {}
            for src in [spec.get("source")] + list(spec.get("sources") or []):
                if not isinstance(src, dict):
                    continue
                if src.get("chart"):
                    inv.workloads.add(app["metadata"]["name"])
                elif isinstance(src.get("path"), str) and src["path"].startswith("apps/"):
                    for f in _manifest_files(checkout / src["path"]):
                        for doc in _yaml_docs(f):
                            add_manifest(inv, doc)
    inv.containers |= inv.workloads
    return inv


def find_checkout(arg: Path | None) -> Path | None:
    if arg is not None:
        return arg
    env = os.environ.get("HOMELAB_K8S_DIR")
    if env:
        return Path(env)
    return DEFAULT_K8S_CHECKOUT if DEFAULT_K8S_CHECKOUT.is_dir() else None


# --- catalog diff ------------------------------------------------------------------


@dataclass
class Diff:
    missing_from_catalog: list[str] = field(default_factory=list)  # deployed, not catalogued
    missing_from_cluster: list[str] = field(default_factory=list)  # catalogued, not deployed

    @property
    def ok(self) -> bool:
        return not self.missing_from_catalog and not self.missing_from_cluster


def expected_containers(svc: dict) -> list[str]:
    """Workloads an entry claims. [] for external / non-workload entries."""
    if svc.get("external"):
        return []
    if "containers" in svc:
        return list(svc["containers"] or [])
    return [svc["name"]]


def diff_catalog(catalog: dict, inv: Inventory, not_shown: dict[str, str] | None = None) -> Diff:
    hidden = set(NOT_SHOWN if not_shown is None else not_shown)
    known = inv.workloads | inv.containers
    diff = Diff()
    claimed: set[str] = set()
    for cat in catalog.get("categories", []):
        for svc in cat.get("services", []):
            for name in expected_containers(svc):
                claimed.add(name)
                if name not in known:
                    diff.missing_from_cluster.append(f"{svc['name']} -> {name}")
    diff.missing_from_catalog = sorted(inv.workloads - claimed - hidden)
    diff.missing_from_cluster.sort()
    return diff


# --- urls --------------------------------------------------------------------------


def probe_url(svc: dict) -> object:
    """The URL to probe for a service: `url` plus `checkPath` when the entry sets one.

    `url` stays the link the site shows; `checkPath` only redirects the liveness probe
    to a path that answers 200 when the root does not (an API's /health).
    """
    url, path = svc.get("url"), svc.get("checkPath")
    if isinstance(url, str) and isinstance(path, str) and path.startswith("/"):
        return url.rstrip("/") + path
    return url


def public_urls(catalog: dict, projects: dict, resume: dict | None = None) -> list[tuple[str, str]]:
    """(label, url) pairs worth checking: https only, LAN-only entries skipped."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(label: str, value: object) -> None:
        if isinstance(value, str) and value.startswith("https://") and value not in seen:
            seen.add(value)
            out.append((label, value))

    basics = (resume or {}).get("basics", {})
    add("resume.basics.url", basics.get("url"))
    for prof in basics.get("profiles", []):
        add(f"resume.profiles.{prof.get('network', '?')}", prof.get("url"))
    add("host.repo", catalog.get("host", {}).get("repo"))
    for cat in catalog.get("categories", []):
        cat_lan = bool(cat.get("lanOnly"))
        for svc in cat.get("services", []):
            if not (cat_lan or svc.get("lanOnly")):
                add(f"services:{svc['name']}.url", probe_url(svc))
            add(f"services:{svc['name']}.repo", svc.get("repo"))
    for proj in projects.get("projects", []):
        for key in ("url", "demo", "repo"):
            add(f"projects:{proj['slug']}.{key}", proj.get(key))
    return out


def is_bot_wall_host(url: str) -> bool:
    return urlsplit(url).hostname in BOT_WALL_HOSTS


def check_url(url: str) -> tuple[bool, str]:
    """HEAD then GET; returns (alive, detail)."""
    import requests

    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    bot_wall = is_bot_wall_host(url)
    last = ""
    for method in ("head", "get"):
        try:
            resp = requests.request(
                method.upper(), url, headers=headers, timeout=TIMEOUT, allow_redirects=True
            )
        except requests.RequestException as exc:
            last = f"{method.upper()} {type(exc).__name__}"
            continue
        if resp.status_code < 400 or resp.status_code in ALIVE_STATUSES:
            return True, f"{method.upper()} {resp.status_code}"
        if bot_wall and resp.status_code in BOT_WALL_STATUSES:
            return True, f"{method.upper()} {resp.status_code} bot wall"
        last = f"{method.upper()} {resp.status_code}"
    return False, last


# --- main --------------------------------------------------------------------------


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--no-urls", action="store_true", help="skip the URL liveness check")
    ap.add_argument(
        "--urls-warn-only", action="store_true", help="report dead URLs but exit 0 for them"
    )
    ap.add_argument(
        "--k8s",
        type=Path,
        metavar="PATH",
        help="homelab-k8s checkout (default: $HOMELAB_K8S_DIR, else ~/repos/homelab-k8s)",
    )
    ap.add_argument(
        "--require-inventory",
        action="store_true",
        help="exit 2 instead of skipping the diff when no homelab-k8s checkout is found",
    )
    ap.add_argument("--catalog", type=Path, default=CONTENT_DIR / "services.json")
    ap.add_argument("--projects", type=Path, default=CONTENT_DIR / "projects.json")
    ap.add_argument("--resume", type=Path, default=CONTENT_DIR / "resume.json")
    args = ap.parse_args(argv)

    catalog = load_json(args.catalog)
    projects = load_json(args.projects) if args.projects.exists() else {"projects": []}
    resume = load_json(args.resume) if args.resume.exists() else {}

    failed = False
    checkout = find_checkout(args.k8s)
    if checkout is None:
        msg = (
            "catalog: inventory diff skipped: no homelab-k8s checkout "
            "(pass --k8s PATH or set HOMELAB_K8S_DIR)"
        )
        if args.require_inventory:
            print(msg, file=sys.stderr)
            return 2
        prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") else ""
        print(prefix + msg)
    else:
        try:
            inv = read_inventory(checkout)
        except (OSError, yaml.YAMLError) as exc:
            print(f"catalog: cannot read {checkout}: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2
        if not inv.workloads:
            print(f"catalog: no workloads found in {checkout}", file=sys.stderr)
            return 2
        print(f"catalog: {checkout}: {len(inv.workloads)} workloads")
        diff = diff_catalog(catalog, inv)
        if diff.missing_from_catalog:
            failed = True
            print("catalog: workloads deployed but not in content/services.json:", file=sys.stderr)
            for n in diff.missing_from_catalog:
                print(f"  x {n}", file=sys.stderr)
        if diff.missing_from_cluster:
            failed = True
            print("catalog: catalog entries Argo CD does not deploy:", file=sys.stderr)
            for n in diff.missing_from_cluster:
                print(f"  x {n}", file=sys.stderr)
        if diff.ok:
            shown_off = sorted(set(NOT_SHOWN) & inv.workloads)
            note = f" ({len(shown_off)} not shown: {', '.join(shown_off)})" if shown_off else ""
            print(f"catalog: {len(inv.workloads)} workloads all accounted for{note}")

    if not args.no_urls:
        dead: list[str] = []
        urls = public_urls(catalog, projects, resume)
        for label, url in urls:
            alive, detail = check_url(url)
            mark = "ok" if alive else "DEAD"
            print(f"  {mark:4} {detail:24} {url}  ({label})")
            if not alive:
                dead.append(f"{url} ({label}): {detail}")
        if dead:
            level = "warning" if args.urls_warn_only else "error"
            print(f"catalog: {len(dead)} dead url(s) [{level}]:", file=sys.stderr)
            for d in dead:
                print(f"  x {d}", file=sys.stderr)
            if not args.urls_warn_only:
                failed = True
        else:
            print(f"catalog: {len(urls)} public urls alive")

    print("catalog: FAILED" if failed else "catalog: OK", file=sys.stderr if failed else sys.stdout)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
