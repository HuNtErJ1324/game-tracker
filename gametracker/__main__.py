"""Game Tracker command line.

  gametracker                 on Windows: run everything on this PC (server, tracker and coach), open the dashboard.
                              Elsewhere (games can only be tracked on Windows): the demo until this machine has a
                              tracker's data, then the server
  gametracker run             server, tracker and coach on this PC (Windows)
  gametracker server          dashboard/database/coach only (e.g. on a home server)
  gametracker agent --server URL --token TOKEN
                              tracker only, reporting to a remote server (saved for next time; Windows)
  gametracker scan            print the games detected on this PC (Windows)
  gametracker token           print the agent token for this server
  gametracker demo            the dashboard with made-up data in a throwaway folder (nothing on this PC is read)
  gametracker valorant-patch [replay] [--write]
                              work out a new VALORANT patch's replay scramble from a saved replay

`python -m gametracker ...` works the same. GAMETRACKER_DATA sets the data folder.
"""
import argparse
import os
import signal
import sys
import threading
import time
import webbrowser

from . import REPO, RUN

WINDOWS_ONLY = ("The tracker reads your launchers, running games and game clients through Windows, so it only runs on "
                "a Windows PC. There, run:\n\n    {cmd}\n")


def _wait_forever(stoppers, alive=lambda: True):
    try:
        while alive():
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping...")
        for s in stoppers:
            s()
        time.sleep(1)


def _need_windows(cmd):
    if sys.platform != "win32":
        sys.exit(WINDOWS_ONLY.format(cmd=cmd))


def _data_folder():
    """Print the data folder, and refuse one the demo filled: real tracking on top of made-up data would mix the two."""
    from . import config, datadir
    if os.path.exists(os.path.join(config.DATA_DIR, datadir.DEMO_MARKER)):
        where = " (./data next to docker-compose.yml)" if _in_container() else ""
        sys.exit(f"{config.DATA_DIR}{where} holds the demo's made-up data. Delete that folder (or point "
                 "GAMETRACKER_DATA at another one) to start tracking for real.")
    print(f"Data folder: {config.DATA_DIR}")


def _in_container():
    return os.path.exists("/.dockerenv")


def _command(sub):
    """How to run another gametracker command the way this one was started, for the hints printed."""
    from . import datadir
    if _in_container():
        return f"docker compose exec gametracker gametracker {sub}"
    if not datadir.in_checkout():
        return f"{RUN} {sub}"  # installed by uvx, which puts no `gametracker` on the PATH
    if sys.platform == "win32":
        return f"start.bat {sub}"
    return f"{'python -m' if os.path.basename(sys.argv[0]) == '__main__.py' else 'uv run'} gametracker {sub}"


def _browse(url):
    """Open the dashboard, unless this is a machine with no desktop (a Linux server: there webbrowser would start a
    text browser in the terminal, if it found one)."""
    if sys.platform in ("win32", "darwin") or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        webbrowser.open(url)


def _started(what, where, port):
    """The line a server prints when it starts. In a container the address it's reached at is Docker's call:
    docker-compose.yml publishes the port on the host's loopback, as PORT from .env."""
    if _in_container():
        return (f"{what} on port {port} in the container; Docker publishes it on the host "
                "(PORT in .env, 8787 by default).")
    return f"{what} {where}  (Ctrl+C to stop)"


def cmd_all(args):
    _need_windows(RUN)
    from . import config, server
    from .agent import Agent
    _data_folder()
    port = args.port or int(config.get("web_port") or 8787)
    server.STATE.local_agent = True
    httpd = server.serve(args.host, port)
    url = f"http://localhost:{port}"
    print(f"Game Tracker running at {url}  (Ctrl+C to stop)")
    agent = Agent(f"http://127.0.0.1:{port}", config.agent_token())
    threading.Thread(target=agent.run, daemon=True, name="agent").start()
    if not args.no_browser:
        _browse(url)
    _wait_forever([agent.stop, httpd.shutdown])


def cmd_server(args):
    from . import datadir
    if os.environ.get("GAMETRACKER_DEMO_IF_EMPTY") == "1":
        folder = datadir.find()
        if datadir.demo_may_fill(folder):  # the demo's own test: if it would refuse, Docker would restart it forever
            print("GAMETRACKER_DEMO_IF_EMPTY is set and there's no data yet: starting the demo.")
            args.no_browser = True
            return cmd_demo(args)
        print(f"GAMETRACKER_DEMO_IF_EMPTY is set, but {folder} already holds data: starting the server.")
    from . import config, server
    _data_folder()
    port = args.port or int(config.get("web_port") or 8787)
    httpd = server.serve(args.host, port)
    print(_started("Game Tracker server", f"on http://{args.host}:{port}", port))
    print(f"Agent token: see Settings in the dashboard, or run `{_command('token')}`.")
    if args.host in ("0.0.0.0", "::") and not _in_container():  # in Docker the bind address is the compose file's call
        print("Note: listening on all interfaces. Prefer --host 127.0.0.1 behind `tailscale serve`, "
              "or bind to this machine's Tailscale IP.")
    if not args.cmd and not args.no_browser:  # started with no command on a Mac or Linux desktop
        _browse(f"http://localhost:{port}")
    _wait_forever([httpd.shutdown])


def cmd_agent(args):
    _need_windows(f"{RUN} agent --server URL --token TOKEN")
    from . import config
    from .agent import Agent
    _data_folder()
    saved = config.load_agent()
    url = args.server or saved.get("server_url")
    token = args.token or saved.get("token")
    if not url or not token:
        sys.exit("First run needs --server URL and --token TOKEN (shown on the server's Settings page).")
    if args.server or args.token:
        config.save_agent(url, token)
    print(f"Game Tracker agent reporting to {url}  (Ctrl+C to stop)")
    agent = Agent(url, token)
    t = threading.Thread(target=agent.run, daemon=True, name="agent")
    t.start()
    _wait_forever([agent.stop], alive=t.is_alive)
    if not agent._stop.is_set():
        sys.exit(1)  # agent gave up (e.g. rejected token); the reason was printed above


def cmd_scan(args):
    _need_windows(f"{RUN} scan")
    from . import detect
    games = detect.scan_all()
    for g in games:
        pt = g["extra"].get("imported_playtime_min")
        print(f"{g['source']:<10} {g['name'][:45]:<45} {f'{pt // 60}h' if pt else '':>6}  {g['install_dir']}")
    print(f"\n{len(games)} games found.")


def cmd_demo(args):
    from . import demo
    httpd, folder, keep = demo.start(args.host, args.port)
    port = httpd.server_address[1]
    url = f"http://localhost:{port}"
    print(_started("Game Tracker demo", f"at {url}", port))
    print(f"Made-up data in {folder}" + ("" if keep else ", deleted when the demo stops"))
    if not args.no_browser:
        _browse(url)
    _wait_forever([httpd.shutdown])
    demo.cleanup(folder, keep)


def cmd_coach_runner(args):
    from . import coach_runner
    coach_runner.serve(port=args.port or 8790)


def cmd_token(args):
    from . import config
    print(config.agent_token())


def cmd_valorant_patch(args):
    from .games.valorant import find_build
    sys.exit(find_build.main(args))


def pick(args):
    """The function that runs the command line's command. With no command: everything on a Windows PC. Anywhere else
    nothing can be tracked, so it's the demo until this machine holds a tracker's data (a server that was set up
    here), then the server."""
    if args.cmd:
        return {"run": cmd_all, "server": cmd_server, "agent": cmd_agent, "scan": cmd_scan, "token": cmd_token,
                "demo": cmd_demo, "coach-runner": cmd_coach_runner, "valorant-patch": cmd_valorant_patch}[args.cmd]
    if sys.platform == "win32":
        return cmd_all
    from . import datadir  # not config: the demo has to pick its own folder before config settles one
    return cmd_server if datadir.has_data(datadir.find()) else cmd_demo


def _elsewhere_note(fn):
    """What a Mac or Linux machine prints first when it's started with no command."""
    if fn is cmd_demo:
        print("This is the demo: everything you'll see is made up. Games can only be tracked on Windows.")
    print(f"To track your games, run this on your Windows gaming PC:\n\n    {RUN}\n\n"
          f"To keep the dashboard on this machine instead, run `{RUN} server` here and point the PC's tracker at it "
          f"(Settings > Run the server elsewhere). More: "
          f"{REPO}/blob/main/docs/setup.md#run-the-server-on-a-home-server-tailscale\n")


def parser():
    """The options shared by several commands work before the command or after it (`--no-browser run`, `run
    --no-browser`). After it, they're the command's own options with no default of their own (SUPPRESS), so a command
    that doesn't repeat one leaves the value given before it, or the main parser's default, in place."""
    p = argparse.ArgumentParser(prog="gametracker", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    log = argparse.ArgumentParser(add_help=False)
    log.add_argument("--log", default=argparse.SUPPRESS, help="append output to this file instead of the console")
    sub = p.add_subparsers(dest="cmd")
    for name in ("run", "server", "demo"):
        sp = sub.add_parser(name, parents=[log])
        sp.add_argument("--host", default=argparse.SUPPRESS)
        sp.add_argument("--port", type=int, default=argparse.SUPPRESS)
        sp.add_argument("--no-browser", action="store_true", default=argparse.SUPPRESS)
    ap = sub.add_parser("agent", parents=[log])
    ap.add_argument("--server", help="e.g. https://homeserver.your-tailnet.ts.net")
    ap.add_argument("--token")
    sub.add_parser("scan", parents=[log])
    sub.add_parser("token", parents=[log])
    cr = sub.add_parser("coach-runner", parents=[log], help="prime-agent coach service (Docker)")
    cr.add_argument("--port", type=int, default=argparse.SUPPRESS)
    vp = sub.add_parser("valorant-patch", parents=[log],
                        help="work out a new VALORANT patch's replay scramble from a saved replay")
    vp.add_argument("replay", nargs="?", help="a .vrf file or match id (default: the newest saved replay, if its "
                                              "patch isn't listed yet)")
    vp.add_argument("--write", action="store_true", help="add the result to movement.BUILDS")
    vp.add_argument("--jobs", type=int, help="processes for the search (default: all cores but two)")
    vp.add_argument("--slots", type=int, default=8, help="steps to allow (every build so far: up to 8)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--log", help="append output to this file instead of the console")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    if args.log:
        os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
        sys.stdout = sys.stderr = open(args.log, "a", encoding="utf-8", buffering=1)
    fn = pick(args)
    if not args.cmd and sys.platform != "win32":
        _elsewhere_note(fn)
    signal.signal(signal.SIGTERM, _stop_signal)  # `docker stop`, `kill`: stop the way Ctrl+C does (the demo cleans up)
    try:
        fn(args)
    except KeyboardInterrupt:
        pass


def _stop_signal(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    main()
