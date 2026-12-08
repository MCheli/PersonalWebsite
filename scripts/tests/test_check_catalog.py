"""Unit tests for scripts/check_catalog.py: the inventory read from a fixture homelab-k8s
tree, the catalog diff and the URL filter, plus the real catalog against a local
homelab-k8s checkout when present."""

import json
from pathlib import Path

import check_catalog as cc
import pytest

# A miniature homelab-k8s: Argo CD Applications pointing at apps/<dir>, one from a Helm
# chart, an AppProject (ignored) and a manifest the kustomization does not list (ignored).
FIXTURE_K8S = {
    "argocd/applications/edge.yaml": """
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: edge, namespace: argocd}
spec:
  source: {repoURL: git@github.com:MCheli/homelab-k8s.git, path: apps/edge}
""",
    "argocd/applications/tallied.yaml": """
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: tallied, namespace: argocd}
spec:
  source: {repoURL: git@github.com:MCheli/homelab-k8s.git, path: apps/tallied}
""",
    "argocd/applications/deptrack.yaml": """
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: deptrack, namespace: argocd}
spec:
  source: {repoURL: git@github.com:MCheli/homelab-k8s.git, path: apps/deptrack}
""",
    "argocd/applications/cloudnative-pg.yaml": """
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: cloudnative-pg, namespace: argocd}
spec:
  source: {repoURL: https://cloudnative-pg.github.io/charts, chart: cloudnative-pg}
""",
    "argocd/applications/project-homelab.yaml": """
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata: {name: homelab, namespace: argocd}
""",
    "apps/edge/kustomization.yaml": "resources:\n  - namespace.yaml\n  - deployment.yaml\n",
    "apps/edge/namespace.yaml": "apiVersion: v1\nkind: Namespace\nmetadata: {name: edge}\n",
    "apps/edge/deployment.yaml": """
apiVersion: apps/v1
kind: Deployment
metadata: {name: nginx}
spec:
  template:
    spec:
      containers:
        - {name: nginx, image: nginx-edge}
        - {name: nginx-exporter, image: nginx/nginx-prometheus-exporter}
""",
    "apps/edge/unused.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: stray}\n",
    "apps/tallied/kustomization.yaml": "resources:\n  - deployment.yaml\n  - postgres.yaml\n",
    "apps/tallied/deployment.yaml": """
apiVersion: apps/v1
kind: Deployment
metadata: {name: tallied}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: tallied-scheduler}
""",
    "apps/tallied/postgres.yaml": """
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata: {name: tallied-db}
""",
    "apps/deptrack/deployment.yaml": """
apiVersion: apps/v1
kind: Deployment
metadata: {name: deptrack-apiserver}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: deptrack-frontend}
""",
}
FIXTURE_WORKLOADS = {
    "nginx",
    "tallied",
    "tallied-scheduler",
    "tallied-db",
    "deptrack-apiserver",
    "deptrack-frontend",
    "cloudnative-pg",
}


def write_k8s(root: Path) -> Path:
    for rel, text in FIXTURE_K8S.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def inventory(*workloads, containers=()):
    return cc.Inventory(workloads=set(workloads), containers=set(workloads) | set(containers))


def catalog(*services, categories=None):
    return {
        "host": {"repo": "https://github.com/MCheli/83rr-poweredge"},
        "categories": categories or [{"id": "all", "title": "All", "services": list(services)}],
    }


def test_read_inventory_follows_applications_and_kustomizations(tmp_path):
    inv = cc.read_inventory(write_k8s(tmp_path))
    assert inv.workloads == FIXTURE_WORKLOADS
    assert "nginx-exporter" in inv.containers
    assert "stray" not in inv.containers  # not in the kustomization's resources


def test_read_inventory_without_applications_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        cc.read_inventory(tmp_path)


def test_diff_passes_when_everything_matches(tmp_path):
    cat = catalog(
        {"name": "nginx"},
        {"name": "nginx-exporter"},
        {"name": "tallied"},
        {"name": "tallied-scheduler"},
        {"name": "tallied-db"},
        {"name": "cloudnative-pg"},
        {"name": "dependency-track", "containers": ["deptrack-apiserver", "deptrack-frontend"]},
        {"name": "homelab-infra", "containers": []},
        {"name": "home-assistant", "external": True},
    )
    diff = cc.diff_catalog(cat, cc.read_inventory(write_k8s(tmp_path)))
    assert diff.ok, (diff.missing_from_catalog, diff.missing_from_cluster)


def test_diff_reports_workloads_missing_from_catalog(tmp_path):
    cat = catalog({"name": "nginx"}, {"name": "tallied"}, {"name": "cloudnative-pg"})
    diff = cc.diff_catalog(cat, cc.read_inventory(write_k8s(tmp_path)))
    assert diff.missing_from_catalog == [
        "deptrack-apiserver",
        "deptrack-frontend",
        "tallied-db",
        "tallied-scheduler",
    ]
    assert diff.missing_from_cluster == []


def test_sidecar_container_can_be_claimed_but_need_not_be():
    inv = inventory("nginx", containers=["nginx-exporter", "reloader"])
    assert cc.diff_catalog(catalog({"name": "nginx"}, {"name": "nginx-exporter"}), inv).ok
    assert cc.diff_catalog(catalog({"name": "nginx"}), inv).ok


def test_diff_reports_catalog_entries_missing_from_cluster():
    cat = catalog(
        {"name": "nginx"},
        {"name": "watchtower"},
        {"name": "dependency-track", "containers": ["deptrack-apiserver", "deptrack-ui"]},
    )
    diff = cc.diff_catalog(cat, inventory("nginx", "deptrack-apiserver"))
    assert diff.missing_from_cluster == [
        "dependency-track -> deptrack-ui",
        "watchtower -> watchtower",
    ]


def test_external_and_empty_containers_are_skipped():
    cat = catalog({"name": "ha", "external": True}, {"name": "repo-only", "containers": []})
    diff = cc.diff_catalog(cat, inventory())
    assert diff.ok


def test_not_shown_workloads_need_no_catalog_entry():
    cat = catalog({"name": "nginx"})
    diff = cc.diff_catalog(
        cat, inventory("nginx", "house-transcriber"), not_shown={"house-transcriber": "why"}
    )
    assert diff.ok
    # Anything not on the list still has to be catalogued.
    diff = cc.diff_catalog(
        cat,
        inventory("nginx", "house-transcriber", "newthing"),
        not_shown={"house-transcriber": "why"},
    )
    assert diff.missing_from_catalog == ["newthing"]


def test_default_not_shown_list_covers_house_transcriber():
    assert "house-transcriber" in cc.NOT_SHOWN
    assert cc.diff_catalog(catalog({"name": "nginx"}), inventory("nginx", "house-transcriber")).ok


def test_public_urls_skip_lan_only_and_non_https():
    cat = catalog(
        categories=[
            {
                "id": "custom",
                "title": "c",
                "services": [
                    {
                        "name": "site",
                        "url": "https://www.markcheli.com",
                        "repo": "https://github.com/MCheli/PersonalWebsite",
                    },
                    {"name": "lan", "url": "https://x.ops.markcheli.com", "lanOnly": True},
                    {"name": "mc", "url": "minecraft.markcheli.com:25565"},
                ],
            },
            {
                "id": "obs",
                "title": "o",
                "lanOnly": True,
                "services": [{"name": "grafana", "url": "https://dashboard.ops.markcheli.com"}],
            },
        ]
    )
    projects = {
        "projects": [
            {
                "slug": "p",
                "url": "https://p.example",
                "demo": "https://d.example",
                "repo": "https://github.com/MCheli/p",
            }
        ]
    }
    resume = {
        "basics": {
            "url": "https://www.markcheli.com",
            "profiles": [{"network": "GitHub", "url": "https://github.com/MCheli"}],
        }
    }
    urls = [u for _, u in cc.public_urls(cat, projects, resume)]
    # Exact-set comparison (CodeQL flagged `"https://…" in urls` as substring sanitization).
    assert set(urls) == {
        "https://www.markcheli.com",
        "https://github.com/MCheli",
        "https://github.com/MCheli/PersonalWebsite",
        "https://github.com/MCheli/83rr-poweredge",
        "https://p.example",
        "https://d.example",
        "https://github.com/MCheli/p",
    }
    assert len(urls) == len(set(urls))


def test_public_urls_probe_check_path_instead_of_root():
    cat = catalog(
        {"name": "api", "url": "https://flask.markcheli.com", "checkPath": "/health"},
        {"name": "slash", "url": "https://x.example/", "checkPath": "/ping"},
        {"name": "plain", "url": "https://y.example"},
    )
    urls = dict(cc.public_urls(cat, {"projects": []}))
    assert urls["services:api.url"] == "https://flask.markcheli.com/health"
    assert urls["services:slash.url"] == "https://x.example/ping"
    assert urls["services:plain.url"] == "https://y.example"


class _Resp:
    def __init__(self, status_code):
        self.status_code = status_code


def _fake_requests(monkeypatch, statuses):
    """Patch requests.request to answer each call with the next status in `statuses`."""
    import requests

    calls = []
    queue = list(statuses)

    def fake(method, url, **kwargs):
        calls.append((method, url))
        return _Resp(queue.pop(0))

    monkeypatch.setattr(requests, "request", fake)
    return calls


@pytest.mark.parametrize("status", [999, 429])
def test_bot_wall_status_counts_as_alive_on_linkedin_only(monkeypatch, status):
    _fake_requests(monkeypatch, [status, status])
    alive, detail = cc.check_url("https://www.linkedin.com/in/someone/")
    assert alive
    assert detail == f"HEAD {status} bot wall"

    _fake_requests(monkeypatch, [status, status])
    alive, detail = cc.check_url("https://example.com/")
    assert not alive
    assert detail == f"GET {status}"


def test_bot_wall_host_still_fails_on_other_errors(monkeypatch):
    _fake_requests(monkeypatch, [404, 404])
    assert cc.check_url("https://www.linkedin.com/in/gone/") == (False, "GET 404")

    import requests

    def boom(method, url, **kwargs):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(requests, "request", boom)
    assert cc.check_url("https://www.linkedin.com/in/gone/") == (False, "GET ConnectionError")


def test_main_run_against_fixture_checkout(tmp_path, capsys):
    k8s = write_k8s(tmp_path / "k8s")
    cat = catalog(
        {"name": "nginx"},
        {"name": "tallied"},
        {"name": "tallied-scheduler"},
        {"name": "tallied-db"},
        {"name": "cloudnative-pg"},
        {"name": "dependency-track", "containers": ["deptrack-apiserver", "deptrack-frontend"]},
    )
    cat_file = tmp_path / "services.json"
    cat_file.write_text(json.dumps(cat))
    rc = cc.main(["--k8s", str(k8s), "--no-urls", "--catalog", str(cat_file)])
    assert rc == 0
    assert "7 workloads all accounted for" in capsys.readouterr().out

    cat["categories"][0]["services"].append({"name": "watchtower"})
    cat_file.write_text(json.dumps(cat))
    rc = cc.main(["--k8s", str(k8s), "--no-urls", "--catalog", str(cat_file)])
    assert rc == 1
    assert "watchtower -> watchtower" in capsys.readouterr().err


def test_unreadable_checkout_exits_2(tmp_path, capsys):
    cat_file = tmp_path / "services.json"
    cat_file.write_text(json.dumps(catalog({"name": "nginx"})))
    rc = cc.main(["--k8s", str(tmp_path / "nope"), "--no-urls", "--catalog", str(cat_file)])
    assert rc == 2
    assert "cannot read" in capsys.readouterr().err


def test_no_checkout_skips_with_warning_or_fails_when_required(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("HOMELAB_K8S_DIR", raising=False)
    monkeypatch.setattr(cc, "DEFAULT_K8S_CHECKOUT", tmp_path / "absent")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    cat_file = tmp_path / "services.json"
    cat_file.write_text(json.dumps(catalog({"name": "nginx"})))
    assert cc.main(["--no-urls", "--catalog", str(cat_file)]) == 0
    assert "::warning::catalog: inventory diff skipped" in capsys.readouterr().out
    assert cc.main(["--no-urls", "--require-inventory", "--catalog", str(cat_file)]) == 2


def test_checkout_found_through_env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMELAB_K8S_DIR", str(tmp_path))
    assert cc.find_checkout(None) == tmp_path
    assert cc.find_checkout(tmp_path / "x") == tmp_path / "x"


LOCAL_CHECKOUT = cc.find_checkout(None)


@pytest.mark.skipif(LOCAL_CHECKOUT is None, reason="no local homelab-k8s checkout")
def test_real_catalog_matches_local_k8s_checkout():
    """When a homelab-k8s checkout is on disk, the committed catalog must match it."""
    rc = cc.main(["--no-urls"])
    assert rc == 0
