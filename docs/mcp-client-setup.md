# MCP Client Setup (`sentinel-mcp`) — **client interop NOT VERIFIED**

> **Important Honesty Note:** `sentinel-mcp` has been tested end-to-end against the MCP Python SDK's own `stdio_client` subprocess client inside `tests/unit/test_mcp_server.py`. Live interoperability with Claude Desktop and Claude Code on this host is **NOT VERIFIED** until tested manually in those clients.

`sentinel-mcp` uses **stdio transport only** (no HTTP/network port) and is **read-only by default** (`heal_locator` proposes patches without modifying repository files).

---

## 1. Claude Desktop (`claude_desktop_config.json`) — *client interop NOT VERIFIED*

**Windows (`%APPDATA%\Claude\claude_desktop_config.json`):**

```json
{
  "mcpServers": {
    "sentinel-qa": {
      "command": "C:\\path\\to\\sentinel-ai-qa\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "sentinel.mcp.server",
        "--knowledge-db",
        "C:\\path\\to\\sentinel-ai-qa\\data\\knowledge.db",
        "--benchmarks-db",
        "C:\\path\\to\\sentinel-ai-qa\\data\\benchmarks.db"
      ],
      "env": {
        "SENTINEL_VECTOR_BACKEND": "auto",
        "SENTINEL_LLM_PROVIDER": "mock"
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
    "sentinel-qa": {
      "type": "stdio",
      "command": ".venv/bin/python",
      "args": [
        "-m",
        "sentinel.mcp.server",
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
claude mcp add sentinel-qa --scope project -- .venv/bin/python -m sentinel.mcp.server
```
