"""Command line entry point: `jobhunt <command>`."""

from __future__ import annotations

import argparse
import asyncio
import sys

from .config import Settings, setup_logging
from .db import STATUSES
from .errors import JobHuntError
from .tools import JobHuntTools


def _table(rows: list[dict], columns: list[str]) -> str:
    if not rows:
        return "(nothing yet)"
    widths = {c: max(len(c), *(len(str(r.get(c) or "")) for r in rows)) for c in columns}
    widths = {c: min(w, 40) for c, w in widths.items()}
    line = "  ".join(c.upper().ljust(widths[c]) for c in columns)
    out = [line, "-" * len(line)]
    for r in rows:
        out.append("  ".join(str(r.get(c) or "")[: widths[c]].ljust(widths[c]) for c in columns))
    return "\n".join(out)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jobhunt", description="Your job search, with Claude.")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("serve", help="run the MCP server (stdio), e.g. for Claude Desktop")

    ui = sub.add_parser("ui", help="open the web interface in your browser")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--no-browser", action="store_true", help="don't open a browser tab")

    c = sub.add_parser("chat", help="chat with the agent in your terminal")
    c.add_argument("prompt", nargs="?", help="optional first message, e.g. a job URL")
    c.add_argument("--ai", choices=["gemini", "claude"], help="override the AI chosen in the app")

    ls = sub.add_parser("list", help="list tracked applications")
    ls.add_argument("--status", choices=STATUSES)

    st = sub.add_parser("status", help="change an application's status")
    st.add_argument("id", type=int)
    st.add_argument("status", choices=STATUSES)
    st.add_argument("--notes")

    em = sub.add_parser("check-email", help="read new job alert emails from Gmail and list the best fits")
    em.add_argument("--all", action="store_true", help="include low-fit jobs")

    lt = sub.add_parser("letters", help="review cover letter drafts")
    lt.add_argument("action", choices=["pending", "show", "approve", "reject"])
    lt.add_argument("id", type=int, nargs="?")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    # The web app also keeps a log file (data/logs/jobhunt.log) to help track down problems.
    setup_logging(settings.log_level, log_file="data/logs/jobhunt.log" if args.command == "ui" else None)

    if args.command == "serve":
        from .server import main as serve

        serve()
        return 0
    tools = JobHuntTools.from_settings(settings)
    if args.command == "chat":
        provider = args.ai or tools.ai.current()
        print(f"Chatting with {provider.title()}. Type 'exit' to quit.")
        if provider == "gemini":
            from .agent_gemini import chat as gemini_chat

            try:
                gemini_chat(tools, args.prompt)
            except JobHuntError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
        else:
            from .agent import chat

            asyncio.run(chat(settings, args.prompt))
        return 0

    if args.command == "ui":
        from .web import run

        run(tools, has_api_key=bool(settings.api_key), port=args.port, open_browser=not args.no_browser)
        return 0
    try:
        if args.command == "list":
            data = tools.list_applications(args.status)
            print(_table(data["applications"], ["id", "company", "title", "status", "match_score", "updated_at"]))
            print("\n" + "  ".join(f"{k}: {v}" for k, v in data["counts"].items()))
        elif args.command == "status":
            app = tools.update_application_status(args.id, args.status, args.notes)
            print(f"#{app['id']} {app['title']} at {app['company']} is now '{app['status']}'.")
        elif args.command == "check-email":
            r = tools.check_email()
            print(f"Read {r['emails_read']} new alert emails: {r['jobs_found']} jobs, {r['new_jobs']} new.")
            data = tools.email_jobs(show_all=args.all)
            print(_table(data["jobs"], ["id", "fit", "title", "company", "location", "source"]))
            if data["hidden"] and not args.all:
                print(f"\n{data['hidden']} low-fit jobs hidden. Use --all to see them.")
        elif args.command == "letters":
            if args.action == "pending":
                print(_table(tools.store.list_letters("pending"), ["id", "company", "title", "created_at"]))
            else:
                if args.id is None:
                    print("Please give a draft id.", file=sys.stderr)
                    return 2
                if args.action == "show":
                    print(tools.store.get_letter(args.id)["body"])
                elif args.action == "approve":
                    print(f"Saved to {tools.approve_cover_letter(args.id)['file_path']}")
                else:
                    tools.reject_cover_letter(args.id)
                    print(f"Draft {args.id} rejected.")
    except JobHuntError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
