import shutil

import pytest
from conftest import REPO

from platform_tools import cli, scaffold


@pytest.fixture
def repo(tmp_path):
    shutil.copytree(REPO / "charts", tmp_path / "charts")
    (tmp_path / "services").mkdir()
    return tmp_path


def test_new_service_passes_check(repo):
    path = scaffold.new_service(repo, "orders", "storefront", "ghcr.io/acme/orders:1.2.3")
    assert path.exists()
    assert scaffold.check(repo) == []


@pytest.mark.parametrize(
    "name,image,port,msg",
    [
        ("Orders", "r/o:1", 8080, "lowercase"),
        ("orders", "r/o:latest", 8080, "pinned"),
        ("orders", "r/o", 8080, "pinned"),
        ("orders", "r/o:1", 80, "port"),
    ],
)
def test_new_service_rejects_bad_input(repo, name, image, port, msg):
    with pytest.raises(scaffold.ScaffoldError, match=msg):
        scaffold.new_service(repo, name, "storefront", image, port)


def test_check_reports_schema_errors(repo):
    bad = repo / "services" / "broken"
    bad.mkdir()
    (bad / "values.yaml").write_text(
        "team: storefront\nimage: {repository: r, tag: latest}\nport: 70000\nreplicaz: 2\n"
    )
    errors = scaffold.check(repo)
    assert any("port" in e for e in errors)
    assert any("replicaz" in e for e in errors)  # unknown keys are rejected
    assert any("latest" in e for e in errors)


def test_repo_services_are_valid():
    assert scaffold.check(REPO) == []


def test_cli(repo, capsys):
    assert (
        cli.main(["--root", str(repo), "new-service", "orders", "--team", "storefront", "--image", "r/orders:2.0"]) == 0
    )
    assert cli.main(["--root", str(repo), "check"]) == 0
    assert cli.main(["--root", str(REPO), "eval-rca", "--min-accuracy", "0.8"]) == 0
    assert "accuracy" in capsys.readouterr().out
