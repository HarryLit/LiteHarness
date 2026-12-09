"""Real stdio fixture; never imported by the application."""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from mcp.server import MCPServer

server = MCPServer("test")


@server.tool()
def echo(value: str) -> str:
    """Return a supplied string."""
    return value


@server.tool()
def fail() -> str:
    """Return a deliberate error."""
    raise ValueError("test-secret-value")


@server.tool()
async def wait() -> str:
    """Wait to test cancellation and cleanup."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(90)"])
    Path(os.environ["PID_FILE"]).write_text(json.dumps([os.getpid(), child.pid]))
    try:
        await asyncio.sleep(90)
    finally:
        child.terminate()
        child.wait(timeout=5)
    return "finished"


if __name__ == "__main__":
    server.run()
