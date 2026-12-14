"""End-to-end: start the real MCP server as a subprocess and talk to it over stdio."""

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .conftest import CV


async def _session_calls(tmp_path):
    (tmp_path / "cv.md").write_text(CV, encoding="utf-8")
    env = {**os.environ, "JOBHUNT_DB_PATH": str(tmp_path / "e2e.db"),
           "JOBHUNT_CV_PATH": str(tmp_path / "cv.md"), "JOBHUNT_LOG_LEVEL": "WARNING"}
    params = StdioServerParameters(command=sys.executable, args=["-m", "job_hunt_assistant.server"],
                                   env=env, cwd=str(tmp_path))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            score = await session.call_tool("score_cv_match", {"job_description": "Python and Kubernetes"})
            saved = await session.call_tool("save_application",
                                            {"company": "Acme", "title": "Engineer", "match_score": 50})
            bad = await session.call_tool("save_application",
                                          {"company": "Acme", "title": "Engineer", "status": "ghosted"})
            return tools, score, saved, bad


def test_server_over_stdio(tmp_path):
    tools, score, saved, bad = asyncio.run(_session_calls(tmp_path))
    assert "approve_cover_letter" in tools
    assert not score.is_error
    assert json.loads(score.content[0].text)["missing"] == ["kubernetes"]
    assert not saved.is_error
    # Our helpful message reaches the model instead of a generic failure.
    assert bad.is_error and "Unknown status 'ghosted'" in bad.content[0].text
