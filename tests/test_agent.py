import asyncio

import pytest

pytest.importorskip("claude_agent_sdk")

from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny  # noqa: E402

from job_hunt_assistant.agent import PREFIX, make_permission_handler  # noqa: E402


def _run(handler, tool, tool_input=None):
    return asyncio.run(handler(tool, tool_input or {}, None))


def test_safe_tools_are_allowed_without_asking():
    asked = []

    async def confirm(q):
        asked.append(q)
        return False

    handler = make_permission_handler(confirm)
    assert isinstance(_run(handler, PREFIX + "score_cv_match"), PermissionResultAllow)
    assert asked == []


def test_saving_a_letter_needs_a_yes():
    async def yes(q):
        return True

    async def no(q):
        return False

    tool = PREFIX + "approve_cover_letter"
    assert isinstance(_run(make_permission_handler(yes), tool, {"draft_id": 1}), PermissionResultAllow)
    assert isinstance(_run(make_permission_handler(no), tool, {"draft_id": 1}), PermissionResultDeny)


def test_other_tools_are_denied():
    async def yes(q):
        return True

    handler = make_permission_handler(yes)
    assert isinstance(_run(handler, "Bash", {"command": "rm -rf /"}), PermissionResultDeny)
    assert isinstance(_run(handler, "mcp__other__approve_cover_letter"), PermissionResultDeny)
