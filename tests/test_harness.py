"""The coach's harness setting: "auto" (the default) runs Claude models through prime-agent when the coach container is
set up or prime-agent is installed, and straight through the Claude API otherwise, so a fresh install needs nothing but
an API key. Runs in child processes, with a stand-in prime-agent, so the one on this machine (if any) is never found.
"""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD = r"""
import json, sys
from gametracker import coach, coach_runner, config
if sys.argv[1] != "-":
    config.update({"coach_backend": sys.argv[1]})
h = coach.harness()
try:
    coach_runner._bin()
    h["error"] = None
except RuntimeError as e:
    h["error"] = str(e)
print(json.dumps(h))
"""


def _harness(tmp_path, setting="-", bin_path=None, coach_url=None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("COACH_URL", "PRIME_AGENT_BIN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
    env.update(GAMETRACKER_DATA=str(tmp_path / "data"), PYTHONIOENCODING="utf-8", HOME=str(tmp_path),
               USERPROFILE=str(tmp_path), PATH=os.path.dirname(sys.executable),
               PRIME_AGENT_BIN=bin_path or str(tmp_path / "no-prime-agent-here"))
    if coach_url:
        env["COACH_URL"] = coach_url
    out = subprocess.run([sys.executable, "-c", CHILD, setting], cwd=ROOT, env=env, capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


def test_auto_without_prime_agent_asks_claude_directly(tmp_path):
    h = _harness(tmp_path)
    assert (h["setting"], h["backend"], h["prime_agent"], h["where"]) == ("auto", "anthropic", False, "here")
    assert "on this machine" in h["error"] and "container" not in h["error"], h["error"]


def test_auto_with_prime_agent_uses_it(tmp_path):
    fake = tmp_path / "prime-agent"
    fake.write_text("")
    h = _harness(tmp_path, bin_path=str(fake))
    assert (h["backend"], h["prime_agent"], h["error"]) == ("prime-agent", True, None)


def test_auto_with_the_coach_container_uses_it(tmp_path):
    h = _harness(tmp_path, coach_url="http://127.0.0.1:9")
    assert (h["backend"], h["where"]) == ("prime-agent", "container")


@pytest.mark.parametrize("setting", ["prime-agent", "anthropic"])
def test_a_chosen_harness_is_kept(tmp_path, setting):
    assert _harness(tmp_path, setting)["backend"] == setting
