"""Tests for single-source version, .env loader, cross-platform installers, and packaging assets."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import biotopo
from biotopo.release_info import (
    DEFAULT_GITHUB_REPO,
    bootstrap_runtime_env,
    compute_deps_hash,
    is_newer_version,
    load_env_file,
    parse_semver,
    read_pyproject_version,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
needs_bash = pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None, reason="scripts for macOS and Linux; `bash` on Windows may be only a door to WSL")


def test_version_matches_pyproject() -> None:
    ver = read_pyproject_version(REPO_ROOT)
    assert ver == biotopo.__version__
    assert DEFAULT_GITHUB_REPO == "inzbomba/BioTop-Revolution"


def test_load_env_file_respects_existing_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        '# comment\n'
        'export BIOTOPO_TEST_A="hello world"\n'
        "BIOTOPO_TEST_B='single'\n"
        "BIOTOPO_TEST_C=plain # trailing comment\n"
        "BIOTOPO_TEST_EXISTING=from_file\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BIOTOPO_TEST_EXISTING", "from_process")
    monkeypatch.delenv("BIOTOPO_TEST_A", raising=False)
    monkeypatch.delenv("BIOTOPO_TEST_B", raising=False)
    monkeypatch.delenv("BIOTOPO_TEST_C", raising=False)

    loaded = load_env_file(env_file)
    assert loaded["BIOTOPO_TEST_A"] == "hello world"
    assert loaded["BIOTOPO_TEST_B"] == "single"
    assert loaded["BIOTOPO_TEST_C"] == "plain"
    assert os.environ["BIOTOPO_TEST_A"] == "hello world"
    assert os.environ["BIOTOPO_TEST_EXISTING"] == "from_process"


def test_bootstrap_runtime_env_installed_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    install_root = tmp_path / "BioTopStudio"
    app_dir = install_root / "app"
    ws_dir = tmp_path / "Documents" / "BioTopStudio"
    app_dir.mkdir(parents=True)
    ws_dir.mkdir(parents=True)

    (install_root / "install_manifest.json").write_text(
        json.dumps({"version": "1.2.0", "workspace_dir": str(ws_dir)}),
        encoding="utf-8",
    )
    (install_root / ".env").write_text("BIOTOPO_TEST_MANAGED=installed_ok\n", encoding="utf-8")

    monkeypatch.delenv("BIOTOPO_WORKSPACE_DIR", raising=False)
    monkeypatch.delenv("BIOTOPO_ENV_FILE", raising=False)
    monkeypatch.delenv("BIOTOPO_TEST_MANAGED", raising=False)

    manifest = bootstrap_runtime_env(app_dir)
    assert manifest["version"] == "1.2.0"
    assert os.environ["BIOTOPO_WORKSPACE_DIR"] == str(ws_dir)
    assert os.environ["BIOTOPO_ENV_FILE"] == str(install_root / ".env")
    assert os.environ["BIOTOPO_TEST_MANAGED"] == "installed_ok"


def test_deps_hash_and_semver() -> None:
    assert parse_semver("v1.2.3") == (1, 2, 3)
    assert is_newer_version("v1.0.1", "1.0.0") is True
    assert is_newer_version("1.0.0", "1.0.0") is False
    assert is_newer_version("0.9.9", "1.0.0") is False

    h1 = compute_deps_hash(REPO_ROOT / "requirements.txt", "3.12")
    h2 = compute_deps_hash(REPO_ROOT / "requirements.txt", "3.12")
    h3 = compute_deps_hash(REPO_ROOT / "requirements.txt", "3.11")
    assert h1 == h2
    assert h1 != h3


@needs_bash
def test_shell_scripts_syntax() -> None:
    scripts = [
        "install_mac_linux.sh",
        "uninstall_mac_linux.sh",
        "start_mac_linux.sh",
        "packaging/macos/build_dmg.sh",
        "packaging/linux/build_deb.sh",
    ]
    for rel in scripts:
        proc = subprocess.run(["bash", "-n", str(REPO_ROOT / rel)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"bash -n failed for {rel}: {proc.stderr}"


@needs_bash
def test_install_upgrade_uninstall_mac_linux_isolated(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    (fake_home / "Desktop").mkdir(parents=True)
    (fake_home / "Documents").mkdir(parents=True)
    install_root = fake_home / ".local" / "share" / "BioTopStudio"
    ws_dir = fake_home / "Documents" / "BioTopStudio"

    env = os.environ.copy()
    env["HOME"] = str(fake_home)
    env["XDG_DATA_HOME"] = str(fake_home / ".local" / "share")
    env["XDG_DOCUMENTS_DIR"] = str(fake_home / "Documents")
    env["BIOTOPO_LANG"] = "en"

    # 1. Fresh install (--skip-venv keeps test offline & <2s)
    res_install = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "install_mac_linux.sh"),
            "--cli",
            "--yes",
            "--no-launch",
            "--skip-venv",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_install.returncode == 0, res_install.stderr + res_install.stdout
    assert (install_root / "install_manifest.json").is_file()
    assert (install_root / "app" / "start.py").is_file()
    assert (fake_home / ".local" / "share" / "applications" / "biotop-studio.desktop").is_file()
    assert (fake_home / ".local" / "share" / "icons" / "hicolor" / "512x512" / "apps" / "biotop-studio.png").is_file()
    assert (fake_home / "Desktop" / "BioTop Studio.desktop").is_file()

    # 2. Simulate user project & .env before upgrade
    user_stl = ws_dir / "workspace" / "outputs" / "my_part.stl"
    user_stl.parent.mkdir(parents=True, exist_ok=True)
    user_stl.write_text("solid test", encoding="utf-8")
    env_file = install_root / ".env"
    env_file.write_text("GEMINI_API_KEY=keep_me\n", encoding="utf-8")
    stale_file = install_root / "app" / "stale_old_version.py"
    stale_file.write_text("# old", encoding="utf-8")

    res_upgrade = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "install_mac_linux.sh"),
            "--update",
            "--cli",
            "--yes",
            "--no-launch",
            "--skip-venv",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_upgrade.returncode == 0, res_upgrade.stderr + res_upgrade.stdout
    assert user_stl.is_file()
    assert env_file.read_text(encoding="utf-8") == "GEMINI_API_KEY=keep_me\n"
    assert not stale_file.exists()

    # 3. Uninstall keeping projects (default)
    res_uninstall_keep = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "uninstall_mac_linux.sh"),
            "--cli",
            "--yes",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_uninstall_keep.returncode == 0, res_uninstall_keep.stderr + res_uninstall_keep.stdout
    assert not install_root.exists()
    assert not (fake_home / "Desktop" / "BioTop Studio.desktop").exists()
    assert not (fake_home / ".local" / "share" / "applications" / "biotop-studio.desktop").exists()
    assert user_stl.is_file()

    # 4. Reinstall and uninstall with --remove-projects
    subprocess.run(
        ["bash", str(REPO_ROOT / "install_mac_linux.sh"), "--cli", "--yes", "--no-launch", "--skip-venv"],
        env=env,
        check=True,
    )
    res_uninstall_purge = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "uninstall_mac_linux.sh"),
            "--cli",
            "--yes",
            "--remove-projects",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_uninstall_purge.returncode == 0, res_uninstall_purge.stderr + res_uninstall_purge.stdout
    assert not install_root.exists()
    assert not ws_dir.exists()


def test_packaging_configs_and_icons_exist() -> None:
    for icon in ("biotop.ico", "biotop.icns", "biotop.png", "biotop_512.png", "biotop.svg"):
        assert (REPO_ROOT / "assets" / "icons" / icon).is_file()

    iss_text = (REPO_ROOT / "packaging" / "windows" / "BioTopStudio.iss").read_text(encoding="utf-8")
    assert "AppId={{B1070P57-UD10-4B10-9F3A-7E2D8C4A1001}" in iss_text
    assert "inzbomba/BioTop-Revolution" in iss_text
    assert "biotop.ico" in iss_text
    assert "start_windows_silent.vbs" in iss_text

    wf_text = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "BioTopStudio.iss" in wf_text
    assert "build_dmg.sh" in wf_text
    assert "build_deb.sh" in wf_text
    assert "softprops/action-gh-release" in wf_text

    if sys.platform != "win32" and shutil.which("dpkg-deb") and shutil.which("bash"):
        # Smoke check build_deb.sh into temp dir
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            proc = subprocess.run(
                ["bash", str(REPO_ROOT / "packaging" / "linux" / "build_deb.sh"), td],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr + proc.stdout
            debs = list(Path(td).glob("*.deb"))
            assert len(debs) == 1
            info = subprocess.run(["dpkg-deb", "--info", str(debs[0])], capture_output=True, text=True, check=True)
            assert "Package: biotop-studio" in info.stdout


def test_windows_installer_regression_guards() -> None:
    ps1_text = (REPO_ROOT / "install_windows.ps1").read_text(encoding="utf-8")
    assert "BlockCopy" not in ps1_text
    assert "System.IO.MemoryStream" in ps1_text
    assert "UseMnemonic = $false" in ps1_text
    assert 'PYTHONUNBUFFERED' in ps1_text
    assert "ensurepip" in ps1_text
    assert "catch {" in ps1_text
    assert '-in @(".env", "biotop.pid", "workspace")) { continue }' in ps1_text      # an update never deletes projects
    assert ps1_text.index("& robocopy.exe $OldWorkspace") < ps1_text.index("Remove-Item -LiteralPath $InstallRoot -Recurse")

    cli_bat = (REPO_ROOT / "install_windows_cli.bat").read_text(encoding="utf-8")
    assert "install_windows.ps1" in cli_bat
    assert "-Cli" in cli_bat

    ver = biotopo.__version__
    iss_text = (REPO_ROOT / "packaging" / "windows" / "BioTopStudio.iss").read_text(encoding="utf-8")
    assert f'#define MyAppVersion "{ver}"' in iss_text
    cff_text = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert f'version: "{ver}"' in cff_text
    assert "inzbomba/BioTop-Revolution" in cff_text


def test_half_made_environment_is_rebuilt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without python3-venv the first start leaves an environment without pip; the next start must not keep it."""
    import start as start_mod

    venv = tmp_path / ".venv"
    py = start_mod._venv_python(venv)
    monkeypatch.setenv("BIOTOPO_VENV_DIR", str(venv))
    calls = []

    def half_made() -> None:
        py.parent.mkdir(parents=True)
        py.write_text("", encoding="utf-8")

    def fails(cmd, **_):
        half_made()
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(start_mod.subprocess, "check_call", fails)
    with pytest.raises(SystemExit):
        start_mod._ensure_venv("en")
    assert not venv.exists()

    half_made()                                                          # left by an older version of the program
    (venv / "old").write_text("", encoding="utf-8")
    monkeypatch.setattr(start_mod, "_has_core_deps", lambda _: False)
    monkeypatch.setattr(start_mod, "_has_pip", lambda _: False)
    monkeypatch.setattr(start_mod, "_venv_python_version", lambda _: (3, 12, 0))

    def works(cmd, **_):
        calls.append(cmd)
        if "venv" in cmd:
            half_made()

    monkeypatch.setattr(start_mod.subprocess, "check_call", works)
    assert start_mod._ensure_venv("en") == py
    assert not (venv / "old").exists()
    assert "venv" in calls[0] and any("install" in c for c in calls)


def test_mark_of_the_windows_installer_is_recognised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """PowerShell 5.1 puts a BOM in front of UTF-8 text; the first start must not install everything again."""
    import start as start_mod

    venv = tmp_path / ".venv"
    py = start_mod._venv_python(venv)
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    (venv / ".biotopo_deps_hash").write_text(compute_deps_hash(REPO_ROOT / "requirements.txt", "3.12"), encoding="utf-8-sig")
    monkeypatch.setenv("BIOTOPO_VENV_DIR", str(venv))
    monkeypatch.setattr(start_mod, "_has_core_deps", lambda _: True)
    monkeypatch.setattr(start_mod, "_venv_python_version", lambda _: (3, 12, 0))
    monkeypatch.setattr(start_mod.subprocess, "check_call", lambda *a, **k: pytest.fail("installs again"))
    assert start_mod._ensure_venv("en") == py


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_projects_go_to_the_folder_of_the_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoding: str) -> None:
    """The Windows installer wrote the manifest with a BOM: it was not read, and an uninstall deleted the projects with the program."""
    app, docs = tmp_path / "app", tmp_path / "Documents"
    old = app / "workspace" / "outputs" / "projects"
    old.mkdir(parents=True)
    (old / "chair.biotop.json").write_text("old", encoding="utf-8")
    (old / "both.biotop.json").write_text("old", encoding="utf-8")
    new = docs / "workspace" / "outputs" / "projects"
    new.mkdir(parents=True)
    (new / "both.biotop.json").write_text("newer", encoding="utf-8")
    (tmp_path / "install_manifest.json").write_text(json.dumps({"workspace_dir": str(docs)}), encoding=encoding)
    monkeypatch.setenv("BIOTOPO_WORKSPACE_DIR", "x")                      # restored after the test
    monkeypatch.delenv("BIOTOPO_WORKSPACE_DIR")
    monkeypatch.setenv("BIOTOPO_ENV_FILE", str(tmp_path / "none.env"))

    bootstrap_runtime_env(app)
    assert os.environ["BIOTOPO_WORKSPACE_DIR"] == str(docs)
    assert (new / "chair.biotop.json").read_text(encoding="utf-8") == "old"
    assert (new / "both.biotop.json").read_text(encoding="utf-8") == "newer"
    assert (old / "chair.biotop.json").exists()

    (new / "chair.biotop.json").unlink()                                 # deleted by the user: it does not come back
    bootstrap_runtime_env(app)
    assert not (new / "chair.biotop.json").exists()
