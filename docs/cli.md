# Command line

Every `gametracker` command and option, and how to teach it a new VALORANT patch.

```text
gametracker                     Windows: server + tracker + coach on this PC (what start.bat runs)
                                elsewhere: the demo until there's data, then the server
gametracker run                 server + tracker + coach on this PC (Windows)
gametracker server [--host H]   server only
gametracker agent --server URL --token T
                                the tracker, reporting to a server elsewhere (Windows)
gametracker scan                list detected games (Windows)
gametracker token               print the agent token
gametracker demo                the dashboard with made-up data (port 8788, throwaway folder)
gametracker valorant-patch [REPLAY] [--write]
                                work out a new VALORANT patch's replay scramble (gaming PC)
gametracker coach-runner        the prime-agent coach service (what the coach container runs)

Options, before or after the command:
  --port N         run, server, demo, coach-runner: the port to listen on
  --host H         run, server, demo: the address to listen on (default 127.0.0.1)
  --no-browser     run, server, demo: don't open the dashboard
  --log FILE       any command: append its output to FILE instead of the console
```

Run through uvx, each is `uvx --from git+https://github.com/HuNtErJ1324/game-tracker gametracker ...`; in a copy of the
repository, `uv run gametracker ...`, `start.bat ...` or `python -m gametracker ...`.

`GAMETRACKER_DATA` overrides the data folder. `GAMETRACKER_DEMO_IF_EMPTY=1` makes `server` start the demo while the data
folder holds no data of its own; the coach container's `coach-home` and `coach-workspace` don't count (Docker uses it
to show something on a new install, see [Run the server on a home server](setup.md#run-the-server-on-a-home-server-tailscale)).

After a VALORANT patch, saved replays from it keep the estimated movement until its scramble is known. Download one of its replays in the game, then run `uv run gametracker valorant-patch --write` (or `start.bat valorant-patch --write`) in a copy of the repository on the gaming PC. It takes the newest saved replay (or the one you name), works out the constants from that file alone in two to five minutes at low priority, checks them by decoding the whole replay (and against Riot's positions when the agent still has that match's details, i.e. it was your latest match), and adds them to `movement.py`. Commit, deploy and restart the agent, and that patch's saved replays are read again on the next sync. Given a replay from a patch already listed, it checks the listed constants instead.
