"""Desktop alert watcher for ProjectFlow.

Polls ProjectFlow (and, opt-in, GitHub) for things worth a desktop
notification -- a task assigned to you, a new chat message, an open pull
request, or any of the reminders/alerts the backend also emails you
(task due dates, status changes, mentions, checklist/sprint/meeting
reminders, witness requests -- see `check_notifications`) -- and fires
`notify-send` for anything new since the last poll.

This module never runs anything on its own just because the package was
installed. A user opts in explicitly:

    projectflow-mcp-alerts install   # writes config, sets up a systemd --user timer
    projectflow-mcp-alerts run       # runs one poll immediately (what the timer calls)
    projectflow-mcp-alerts status    # shows whether the timer is active
    projectflow-mcp-alerts uninstall # removes the timer (keeps your config)

Linux + systemd user services only, for now.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

CONFIG_PATH = Path.home() / ".config/projectflow-alerts/config.env"
STATE_PATH = Path.home() / ".local/state/projectflow-alerts/state.json"
BIN_PATH = Path.home() / ".local/bin/projectflow-mcp-alerts"
SYSTEMD_DIR = Path.home() / ".config/systemd/user"
SERVICE_NAME = "projectflow-alerts.service"
TIMER_NAME = "projectflow-alerts.timer"

DEFAULT_API_URL = "https://projectflow.thuthuka.tech/api"


# --------------------------------------------------------------------------
# config / state
# --------------------------------------------------------------------------

def load_config() -> dict:
    cfg = {}
    if CONFIG_PATH.exists():
        for line in CONFIG_PATH.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2))


def notify(summary: str, body: str, urgency: str = "normal") -> None:
    if shutil.which("notify-send") is None:
        print(f"[notify-send missing] {summary}: {body}", file=sys.stderr)
        return
    subprocess.run(
        ["notify-send", "-u", urgency, "-a", "ProjectFlow", summary, body[:300]],
        check=False,
    )


# --------------------------------------------------------------------------
# ProjectFlow polling
# --------------------------------------------------------------------------

def projectflow_client(cfg: dict) -> tuple[httpx.Client, dict]:
    email = cfg.get("PROJECTFLOW_EMAIL") or os.environ["PROJECTFLOW_EMAIL"]
    password = cfg.get("PROJECTFLOW_PASSWORD") or os.environ["PROJECTFLOW_PASSWORD"]
    base_url = cfg.get("PROJECTFLOW_API_URL") or os.environ.get(
        "PROJECTFLOW_API_URL", DEFAULT_API_URL
    )
    client = httpx.Client(base_url=base_url, timeout=15.0)
    res = client.post("/auth/login/", json={"email": email, "password": password})
    res.raise_for_status()
    data = res.json()
    token = data.get("access_token")
    if not token:
        raise RuntimeError("ProjectFlow login returned no access token")
    client.headers["Authorization"] = f"Bearer {token}"
    return client, (data.get("user") or {})


def check_tasks(client: httpx.Client, user_id: str, state: dict) -> None:
    res = client.get("/tasks/")
    res.raise_for_status()
    tasks = res.json()
    if isinstance(tasks, dict):
        tasks = tasks.get("results", [])

    seen = state.setdefault("seen_task_ids", [])
    seen_set = set(seen)
    is_first_run = not seen

    new_ids = []
    for t in tasks:
        is_assignee = (t.get("assignee") == user_id) or (user_id in (t.get("assignees") or []))
        if not is_assignee:
            continue
        tid = str(t.get("id"))
        new_ids.append(tid)
        if tid not in seen_set and not is_first_run:
            project = t.get("project_name") or "Unknown project"
            notify(
                "ProjectFlow: new task assigned",
                f"[{project}] {t.get('title')} [{t.get('priority')}] ({t.get('status')})",
            )

    state["seen_task_ids"] = new_ids


def check_messages(client: httpx.Client, state: dict) -> None:
    res = client.get("/conversations/")
    res.raise_for_status()
    conversations = res.json()
    if isinstance(conversations, dict):
        conversations = conversations.get("results", [])

    last_seen = state.setdefault("last_message_per_conversation", {})
    is_first_run = not last_seen

    for c in conversations:
        cid = str(c.get("id"))
        last = c.get("last_message") or {}
        msg_id = str(last.get("id")) if last.get("id") is not None else None
        if msg_id is None:
            continue
        if last_seen.get(cid) != msg_id and not is_first_run:
            label = c.get("project_name") if c.get("kind") == "project" else "Direct Message"
            sender = last.get("sender_name", "Someone")
            notify(f"ProjectFlow: {label}", f"{sender}: {last.get('body', '')}")
        last_seen[cid] = msg_id


def check_notifications(client: httpx.Client, state: dict) -> None:
    """Poll the generic ProjectFlow notifications feed.

    The backend (users/notification_services.py) funnels every reminder and
    alert it also emails -- task due/assigned/status-changed, chat mentions,
    project-referenced-in-chat, checklist reminders, sprint morning/close
    reminders, meeting reminders, witness requests -- through one
    `Notification` row per user (`create_notification`/`deliver_notification`).
    Polling this single endpoint, rather than re-implementing each category
    here, means a new notification type added on the backend is covered
    automatically without an alerts.py change.
    """
    res = client.get("/users/notifications/")
    res.raise_for_status()
    notifications = res.json()
    if isinstance(notifications, dict):
        notifications = notifications.get("results", [])

    seen = state.setdefault("seen_notification_ids", [])
    seen_set = set(seen)
    is_first_run = not seen

    # Keep only recent IDs so this list doesn't grow forever across months
    # of polling; the backend already orders newest-first.
    new_seen = [str(n.get("id")) for n in notifications[:200]]

    urgent_types = {"witness_requested", "broadcast"}
    for n in notifications:
        nid = str(n.get("id"))
        if nid in seen_set or is_first_run:
            continue
        urgency = "critical" if n.get("type") in urgent_types else "normal"
        notify(
            f"ProjectFlow: {n.get('title', 'Notification')}",
            n.get("message", ""),
            urgency=urgency,
        )

    state["seen_notification_ids"] = new_seen


def check_github_prs(state: dict) -> None:
    if not state.get("_github_poll") or shutil.which("gh") is None:
        return

    seen = state.setdefault("seen_pr_urls", [])
    seen_set = set(seen)
    is_first_run = not seen
    new_seen = []

    queries = [
        ("opened by you", ["gh", "search", "prs", "--author=@me", "--state=open",
                            "--json", "url,title,repository"]),
        ("review requested", ["gh", "search", "prs", "--review-requested=@me", "--state=open",
                               "--json", "url,title,repository"]),
    ]
    for label, cmd in queries:
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)
            prs = json.loads(out.stdout or "[]")
        except Exception:
            continue
        for pr in prs:
            url = pr.get("url")
            if not url:
                continue
            new_seen.append(url)
            if url not in seen_set and not is_first_run:
                repo = (pr.get("repository") or {}).get("name", "")
                notify(f"GitHub PR ({label}): {repo}", pr.get("title", ""))

    state["seen_pr_urls"] = list(set(new_seen))


def run_once() -> int:
    cfg = load_config()
    state = load_state()
    state["_github_poll"] = cfg.get("GITHUB_POLL", "0") == "1"

    try:
        client, user = projectflow_client(cfg)
    except Exception as e:
        notify("ProjectFlow watcher: login failed", str(e), urgency="critical")
        return 1

    user_id = user.get("id")
    for fn, label in (
        (lambda: check_tasks(client, user_id, state), "task check"),
        (lambda: check_messages(client, state), "message check"),
        (lambda: check_notifications(client, state), "notification check"),
        (lambda: check_github_prs(state), "github check"),
    ):
        try:
            fn()
        except Exception as e:
            print(f"{label} failed: {e}", file=sys.stderr)

    save_state(state)
    return 0


# --------------------------------------------------------------------------
# install / uninstall / status
# --------------------------------------------------------------------------

SERVICE_UNIT = """[Unit]
Description=ProjectFlow desktop alert poll (tasks, messages, GitHub PRs)

[Service]
Type=oneshot
ExecStart={exec_path} run
Environment=DISPLAY=:0
Environment=XDG_RUNTIME_DIR=%t
"""

TIMER_UNIT = """[Unit]
Description=Run ProjectFlow desktop alert poll every {interval} minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec={interval}min
Persistent=true

[Install]
WantedBy=timers.target
"""


def cmd_install(args: argparse.Namespace) -> int:
    if shutil.which("systemctl") is None:
        print("systemd not found -- this installer only supports Linux with a user systemd "
              "instance. Run `projectflow-mcp-alerts run` yourself on a schedule instead.",
              file=sys.stderr)
        return 1

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if CONFIG_PATH.exists() and not args.force:
        print(f"{CONFIG_PATH} already exists; leaving it. Pass --force to overwrite.")
    else:
        email = args.email or os.environ.get("PROJECTFLOW_EMAIL") or input("ProjectFlow email: ").strip()
        password = args.password or os.environ.get("PROJECTFLOW_PASSWORD")
        if not password:
            import getpass
            password = getpass.getpass("ProjectFlow password: ")
        api_url = args.api_url or os.environ.get("PROJECTFLOW_API_URL", DEFAULT_API_URL)
        github_poll = "1" if args.github else "0"

        CONFIG_PATH.write_text(
            f"PROJECTFLOW_EMAIL={email}\n"
            f"PROJECTFLOW_PASSWORD={password}\n"
            f"PROJECTFLOW_API_URL={api_url}\n"
            f"GITHUB_POLL={github_poll}\n"
        )
        CONFIG_PATH.chmod(0o600)
        print(f"Wrote {CONFIG_PATH} (mode 600).")

    # quick sanity check before wiring up the timer
    cfg = load_config()
    try:
        client, _ = projectflow_client(cfg)
        client.close()
        print("Login check: OK")
    except Exception as e:
        print(f"Login check FAILED: {e}\nFix the config and re-run install.", file=sys.stderr)
        return 1

    SYSTEMD_DIR.mkdir(parents=True, exist_ok=True)
    exec_path = sys.argv[0]
    if not os.path.isabs(exec_path):
        exec_path = shutil.which("projectflow-mcp-alerts") or str(BIN_PATH)
    (SYSTEMD_DIR / SERVICE_NAME).write_text(SERVICE_UNIT.format(exec_path=exec_path))
    (SYSTEMD_DIR / TIMER_NAME).write_text(TIMER_UNIT.format(interval=args.interval))

    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", TIMER_NAME], check=True)
    subprocess.run(["loginctl", "enable-linger", os.environ.get("USER", "")], check=False)

    # establish a baseline so the first tick doesn't dump every existing
    # task/message/PR as "new"
    run_once()

    print(f"Installed. Polling every {args.interval} min via systemd --user timer "
          f"'{TIMER_NAME}'.\nCheck status: projectflow-mcp-alerts status")
    return 0


def cmd_uninstall(_args: argparse.Namespace) -> int:
    if shutil.which("systemctl") is None:
        return 0
    subprocess.run(["systemctl", "--user", "disable", "--now", TIMER_NAME], check=False)
    for p in (SYSTEMD_DIR / SERVICE_NAME, SYSTEMD_DIR / TIMER_NAME):
        if p.exists():
            p.unlink()
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
    print("Timer removed. Config and state left in place "
          f"({CONFIG_PATH}, {STATE_PATH}) -- delete them yourself if you want a clean slate.")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    if shutil.which("systemctl") is None:
        print("systemd not available on this system.")
        return 1
    subprocess.run(["systemctl", "--user", "list-timers", TIMER_NAME, "--no-pager"], check=False)
    subprocess.run(["systemctl", "--user", "status", SERVICE_NAME, "--no-pager", "-n", "5"],
                   check=False)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="projectflow-mcp-alerts",
                                      description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Run one poll now (what the timer calls)")
    p_run.set_defaults(func=lambda a: run_once())

    p_install = sub.add_parser("install", help="Set up config + a systemd --user timer")
    p_install.add_argument("--email")
    p_install.add_argument("--password", help="Avoid this flag on a shared machine -- it "
                            "lands in shell history. Omit it and you'll be prompted instead.")
    p_install.add_argument("--api-url")
    p_install.add_argument("--interval", type=int, default=3, help="Minutes between polls (default 3)")
    p_install.add_argument("--github", action="store_true",
                            help="Also poll GitHub PRs via the `gh` CLI (needs `gh auth login`)")
    p_install.add_argument("--force", action="store_true", help="Overwrite existing config")
    p_install.set_defaults(func=cmd_install)

    p_uninstall = sub.add_parser("uninstall", help="Remove the systemd timer")
    p_uninstall.set_defaults(func=cmd_uninstall)

    p_status = sub.add_parser("status", help="Show timer/service status")
    p_status.set_defaults(func=cmd_status)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
