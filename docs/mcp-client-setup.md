# MCP Client Setup (`healtriage-mcp`) — **client interop NOT VERIFIED**

> **Important Honesty Note:** `healtriage-mcp` has been tested end-to-end against the MCP Python SDK's own `stdio_client` subprocess client inside `tests/unit/test_mcp_server.py`. Live interoperability with Claude Desktop and Claude Code on this host is **NOT VERIFIED** until tested manually in those clients.

`healtriage-mcp` uses **stdio transport only** (no HTTP/network port) and is **read-only by default** (`heal_locator` proposes patches without modifying repository files).

---

## 1. Claude Desktop (`claude_desktop_config.json`) — *client interop NOT VERIFIED*

**Windows (`%APPDATA%\Claude\claude_desktop_config.json`):**

```json
{
  "mcpServers": {
    "healtriage-qa": {
      "command": "C:\\path\\to\\healtriage-qa\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "healtriage.mcp.server",
        "--knowledge-db",
        "C:\\path\\to\\healtriage-qa\\data\\knowledge.db",
        "--benchmarks-db",
        "C:\\path\\to\\healtriage-qa\\data\\benchmarks.db"
      ],
      "env": {
        "HEALTRIAGE_VECTOR_BACKEND": "auto",
        "HEALTRIAGE_LLM_PROVIDER": "mock"
      }
    }
  }
}
```

---

## 2. Claude Code (`.mcp.json` / `claude mcp add`) — *client interop NOT VERIFIED*

**Project-scoped `.mcp.json` (Linux / macOS / CI):**

```json
{
  "mcpServers": {
    "healtriage-qa": {
      "type": "stdio",
      "command": ".venv/bin/python",
      "args": [
        "-m",
        "healtriage.mcp.server",
        "--knowledge-db",
        "data/knowledge.db",
        "--benchmarks-db",
        "data/benchmarks.db"
      ]
    }
  }
}
```

**Equivalent CLI registration:**

```bash
claude mcp add healtriage-qa --scope project -- .venv/bin/python -m healtriage.mcp.server
```
