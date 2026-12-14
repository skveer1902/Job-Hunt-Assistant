"""A terminal agent built with the Claude Agent SDK.

It starts the MCP server as a subprocess, gives Claude only the job hunt tools
(no shell, no file editing), and asks YOU before any cover letter is saved.
"""

from __future__ import annotations

import asyncio
import sys
from typing import Any, Awaitable, Callable

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

from .config import Settings

SERVER_NAME = "jobhunt"
PREFIX = f"mcp__{SERVER_NAME}__"

# Tools Claude may call freely.
AUTO_ALLOWED = [
    "fetch_job_posting",
    "score_cv_match",
    "save_application",
    "update_application_status",
    "list_applications",
    "draft_cover_letter",
    "reject_cover_letter",
    "search_jobs",
    "more_jobs",
    "save_search_result",
    "watch_company",
    "check_email_alerts",
    "list_email_jobs",
    "add_email_job",
]
# Tools that always need the user's yes first.
NEEDS_APPROVAL = {"approve_cover_letter"}

SYSTEM_PROMPT = """You are a job search assistant with tools to fetch job postings,
score the user's CV against them, track applications and draft cover letters.

When the user gives you a job URL:
1. fetch_job_posting, 2. score_cv_match with the description,
3. summarise the score, strengths and the most important gaps in a few lines,
4. save_application with the match score unless the user says otherwise.
When asked to find jobs, call search_jobs and list the results briefly (role, company,
location, score, main gaps), 20 at a time; call more_jobs when the user wants more.
When asked about job alerts or emails, call check_email_alerts, then list_email_jobs, and
present the best fits 20 at a time with the reason each one fits.
When asked for a cover letter, call draft_cover_letter, show the full draft, then
ask whether to approve it. Only call approve_cover_letter if the user says yes.
Be concise and honest: never suggest the user claim skills they don't have."""

Confirm = Callable[[str], Awaitable[bool]]


async def ask_in_terminal(question: str) -> bool:
    answer = await asyncio.to_thread(input, f"\n{question} [y/N] ")
    return answer.strip().lower() in ("y", "yes")


def make_permission_handler(confirm: Confirm = ask_in_terminal):
    """Allow the listed job hunt tools, ask before saving a letter, deny the rest."""

    async def can_use_tool(tool_name: str, tool_input: dict[str, Any], context: Any):
        short = tool_name.removeprefix(PREFIX)
        if tool_name.startswith(PREFIX) and short in NEEDS_APPROVAL:
            draft_id = tool_input.get("draft_id")
            if await confirm(f"Save cover letter draft {draft_id} as final?"):
                return PermissionResultAllow()
            return PermissionResultDeny(message="The user did not approve this draft. Ask what to change.")
        if tool_name.startswith(PREFIX) and short in AUTO_ALLOWED:
            return PermissionResultAllow()
        return PermissionResultDeny(message=f"Tool '{tool_name}' is not available in this app.")

    return can_use_tool


def build_options(settings: Settings, confirm: Confirm = ask_in_terminal) -> ClaudeAgentOptions:
    env = {"ANTHROPIC_API_KEY": settings.api_key} if settings.api_key else {}
    return ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        model=settings.model,
        tools=[],  # no built-in tools (Bash, Edit, ...): only our MCP tools
        mcp_servers={
            SERVER_NAME: {
                "type": "stdio",
                "command": sys.executable,
                "args": ["-m", "job_hunt_assistant.server"],
                "env": env,
            }
        },
        allowed_tools=[PREFIX + t for t in AUTO_ALLOWED],
        can_use_tool=make_permission_handler(confirm),
        env=env,
        max_turns=20,
    )


async def _print_reply(client: ClaudeSDKClient) -> None:
    async for message in client.receive_response():
        if isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, TextBlock):
                    print(block.text, flush=True)
                elif isinstance(block, ToolUseBlock):
                    print(f"  -> {block.name.removeprefix(PREFIX)}", file=sys.stderr, flush=True)
        elif isinstance(message, ResultMessage) and message.total_cost_usd:
            print(f"  (cost ${message.total_cost_usd:.4f})", file=sys.stderr, flush=True)


async def chat(settings: Settings, first_prompt: str | None = None) -> None:
    async with ClaudeSDKClient(options=build_options(settings)) as client:
        prompt = first_prompt
        while True:
            if not prompt:
                try:
                    prompt = (await asyncio.to_thread(input, "\nyou> ")).strip()
                except (EOFError, KeyboardInterrupt):
                    break
                if prompt.lower() in ("exit", "quit", ""):
                    break
            await client.query(prompt)
            await _print_reply(client)
            prompt = None
