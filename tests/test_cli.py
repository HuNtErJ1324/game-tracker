"""The command line's dispatch and the data folder, without starting anything: the commands that would run are swapped
for stubs, so no test here tracks games, scans this PC or opens a server.
"""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from gametracker import RUN, __main__ as cli, datadir  # noqa: E402

SERVER = cli.cmd_server  # the real one, for the test that stops it before it starts anything


@pytest.fixture
def stubs(monkeypatch):
    """Every command records its call instead of running."""
    calls = []
    for name in ("cmd_all", "cmd_server", "cmd_agent", "cmd_scan", "cmd_demo", "cmd_token", "cmd_coach_runner",
                 "cmd_valorant_patch"):
        monkeypatch.setattr(cli, name, lambda args, name=name: calls.append(name))
    return calls


def _data(monkeypatch, folder, *files):
    os.makedirs(folder, exist_ok=True)
    for f in files:
        open(os.path.join(folder, f), "w").close()
    monkeypatch.setenv("GAMETRACKER_DATA", str(folder))


def test_no_command_on_windows_runs_everything(monkeypatch, stubs, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    _data(monkeypatch, tmp_path / "data")  # no data yet: still the real thing, not the demo
    cli.main([])
    assert stubs == ["cmd_all"]


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_no_command_elsewhere_is_the_demo_until_there_is_data(monkeypatch, stubs, tmp_path, capsys, platform):
    monkeypatch.setattr(sys, "platform", platform)
    _data(monkeypatch, tmp_path / "data")
    cli.main([])
    assert stubs == ["cmd_demo"]
    out = capsys.readouterr().out
    assert RUN in out and "Windows" in out
    _data(monkeypatch, tmp_path / "data", "config.json")  # a server was set up on this machine
    cli.main([])
    assert stubs == ["cmd_demo", "cmd_server"]


def test_the_demos_own_data_doesnt_count(monkeypatch, stubs, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    _data(monkeypatch, tmp_path / "data", "gametracker.db", "config.json", datadir.DEMO_MARKER)
    cli.main([])
    assert stubs == ["cmd_demo"]


@pytest.mark.parametrize("argv, called", [(["run"], "cmd_all"), (["server"], "cmd_server"), (["demo"], "cmd_demo"),
                                          (["agent"], "cmd_agent"), (["scan"], "cmd_scan"), (["token"], "cmd_token")])
def test_commands(monkeypatch, stubs, tmp_path, argv, called):
    monkeypatch.setattr(sys, "platform", "linux")
    _data(monkeypatch, tmp_path / "data")
    cli.main(argv)
    assert stubs == [called]


def test_demo_if_empty(monkeypatch, stubs, tmp_path):
    """The Docker image's switch: `server` shows the demo while the data folder is empty (Docker's empty mount
    folders included)."""
    _data(monkeypatch, tmp_path / "data")
    os.makedirs(tmp_path / "data" / "coach-home")
    monkeypatch.setenv("GAMETRACKER_DEMO_IF_EMPTY", "1")
    args = cli.parser().parse_args(["server", "--host", "0.0.0.0", "--port", "18799"])
    SERVER(args)
    assert stubs == ["cmd_demo"] and args.no_browser


# Outside Windows there's no winreg, and agent, scan and run say why they can't run instead of failing to import it.
CHILD = r"""
import sys
sys.modules["winreg"] = None  # as on Linux: importing it fails
sys.platform = "linux"
from gametracker import __main__ as cli
try:
    cli.main(sys.argv[1:])
except SystemExit as e:
    print("EXIT", e.code)
"""


@pytest.mark.parametrize("argv", [["agent", "--server", "http://127.0.0.1:9", "--token", "x"], ["scan"], ["run"]])
def test_windows_only_commands_explain_themselves(tmp_path, argv):
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
    env.update(GAMETRACKER_DATA=str(tmp_path / "data"), PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", CHILD, *argv], cwd=ROOT, env=env, capture_output=True, text=True,
                         timeout=60)
    assert "only runs on a Windows PC" in out.stdout + out.stderr, out.stdout + out.stderr
    assert "ModuleNotFoundError" not in out.stderr and "ImportError" not in out.stderr, out.stderr
    assert not os.path.exists(tmp_path / "data" / "agent.json")  # nothing was saved or started


def test_data_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("GAMETRACKER_DATA", str(tmp_path / "mine"))
    assert datadir.find() == str(tmp_path / "mine")
    monkeypatch.delenv("GAMETRACKER_DATA")
    assert datadir.find() == os.path.join(datadir.ROOT, "data")  # a copy of the repository keeps data/ next to it
    monkeypatch.setattr(datadir, "ROOT", str(tmp_path / "site-packages"))  # installed as a package (uvx)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert datadir.find() == os.path.join(str(tmp_path / "local"), "GameTracker", "data")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert datadir.find() == os.path.join(str(tmp_path / "home"), "Library", "Application Support", "GameTracker")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert datadir.find() == os.path.join(str(tmp_path / "xdg"), "gametracker")
    monkeypatch.delenv("XDG_DATA_HOME")
    assert datadir.find() == os.path.join(str(tmp_path / "home"), ".local", "share", "gametracker")


def test_hints_name_a_command_that_works_here(monkeypatch, tmp_path):
    """The commands the server suggests (`... token`) are run the way it was started: there's no `gametracker` on
    the PATH with uvx, or in a copy of the repository."""
    monkeypatch.setattr(cli, "_in_container", lambda: False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", ["/home/someone/game-tracker/.venv/bin/gametracker", "server"])
    assert cli._command("token") == "uv run gametracker token"  # this copy of the repository
    monkeypatch.setattr(sys, "argv", [os.path.join(ROOT, "gametracker", "__main__.py"), "server"])
    assert cli._command("token") == "python -m gametracker token"
    monkeypatch.setattr(sys, "platform", "win32")
    assert cli._command("token") == "start.bat token"
    monkeypatch.setattr(datadir, "ROOT", str(tmp_path / "site-packages"))  # installed as a package (uvx)
    assert cli._command("token") == f"{RUN} token"
    assert cli._started("Game Tracker demo", "at http://localhost:8788", 8788).startswith(
        "Game Tracker demo at http://localhost:8788")
    monkeypatch.setattr(cli, "_in_container", lambda: True)
    assert cli._command("token") == "docker compose exec gametracker gametracker token"
    # the container's own port and localhost are not where the host reaches it
    assert "localhost" not in cli._started("Game Tracker demo", "at http://localhost:8787", 8787)


def test_no_tracking_on_top_of_the_demos_data(tmp_path):
    """A data folder the demo filled (e.g. a Docker volume that showed the demo) is refused by the real server, rather
    than mixing made-up data with yours."""
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / datadir.DEMO_MARKER).write_text("")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY",
                                                            "GAMETRACKER_DEMO_IF_EMPTY")}
    env.update(GAMETRACKER_DATA=str(folder), PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-m", "gametracker", "server", "--port", "1"], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 1 and "holds the demo's made-up data" in out.stderr, (out.returncode, out.stderr)
    assert sorted(os.listdir(folder)) == [datadir.DEMO_MARKER]
