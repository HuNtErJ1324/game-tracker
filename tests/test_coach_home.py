"""Without Docker the coach runner keeps prime-agent's files in the tracker's own coach home: its model list goes there,
never into the prime-agent home of whoever runs the tracker. Runs in a child process, with HOME pointing at a stand-in
for the user's home folder.
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD = r"""
from gametracker import coach
runner = coach._local_runner()
runner._sync_models_json()
print(runner.HOME)
"""


def test_models_json_goes_to_the_coach_home(tmp_path):
    user_home, data = tmp_path / "user-home", tmp_path / "data"
    user_home.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("COACH_HOME", "COACH_WORKSPACE", "COACH_URL")}
    env.update(HOME=str(user_home), USERPROFILE=str(user_home), GAMETRACKER_DATA=str(data), PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", CHILD], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert os.path.samefile(out.stdout.strip(), data / "coach-home")
    models = data / "coach-home" / ".prime" / "agent" / "models.json"
    assert models.exists(), "the runner's GPT model entries weren't written to the coach home"
    assert json.loads(models.read_text(encoding="utf-8"))["providers"]["openai-codex"]["models"]
    assert not any(user_home.rglob("*")), "the runner wrote into the user's own home"
