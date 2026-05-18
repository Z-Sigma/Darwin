import json
import os
import subprocess
import threading
from typing import Any, Dict, List, Optional


class MCPStdioClient:
    """Minimal MCP client over stdio (JSON-RPC newline-delimited)."""

    def __init__(self, command: str, args: List[str], env: Optional[Dict[str, str]] = None):
        self._command = command
        self._args = args
        self._env = {**os.environ, **(env or {})}
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._next_id = 0
        self._initialized = False

    def start(self) -> None:
        if self._proc:
            return
        self._proc = subprocess.Popen(
            [self._command] + self._args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=self._env,
            bufsize=1,
        )
        self.initialize()

    def close(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                self._proc.kill()
        self._proc = None
        self._initialized = False

    def initialize(self) -> None:
        result = self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "darwin-worker", "version": "1.0"},
            },
        )
        self._notify("notifications/initialized", {})
        self._initialized = True
        return result

    def list_tools(self) -> List[Dict[str, Any]]:
        self._ensure_started()
        result = self._request("tools/list", {})
        return result.get("tools", []) if isinstance(result, dict) else []

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Any:
        self._ensure_started()
        result = self._request("tools/call", {"name": name, "arguments": arguments or {}})
        return result

    def _ensure_started(self) -> None:
        if not self._proc or not self._initialized:
            raise RuntimeError("MCP client not started")

    def _notify(self, method: str, params: Dict[str, Any]) -> None:
        assert self._proc and self._proc.stdin
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        with self._lock:
            self._proc.stdin.write(json.dumps(msg) + "\n")
            self._proc.stdin.flush()

    def _request(self, method: str, params: Dict[str, Any]) -> Any:
        assert self._proc and self._proc.stdin and self._proc.stdout
        self._next_id += 1
        req_id = self._next_id
        msg = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
        with self._lock:
            self._proc.stdin.write(json.dumps(msg) + "\n")
            self._proc.stdin.flush()
            while True:
                line = self._proc.stdout.readline()
                if not line:
                    raise RuntimeError("MCP server closed stdout")
                line = line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if payload.get("id") == req_id:
                    if "error" in payload:
                        raise RuntimeError(payload["error"])
                    return payload.get("result")
                # ignore notifications


class MCPManager:
    """Loads MCP servers from JSON config and pools clients."""

    def __init__(self, config_path: str):
        self.config_path = config_path
        self._clients: Dict[str, MCPStdioClient] = {}
        self._config = self._load()

    def _load(self) -> Dict[str, Any]:
        if not os.path.isfile(self.config_path):
            return {"servers": {}}
        with open(self.config_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def servers(self) -> List[str]:
        return list(self._config.get("servers", {}).keys())

    def get_client(self, server: str) -> MCPStdioClient:
        if server in self._clients:
            return self._clients[server]
        servers = self._config.get("servers", {})
        if server not in servers:
            raise KeyError(f"Unknown MCP server '{server}'. Available: {list(servers.keys())}")
        cfg = servers[server]
        command = cfg["command"]
        args = cfg.get("args", [])
        env = cfg.get("env")
        client = MCPStdioClient(command, args, env)
        client.start()
        self._clients[server] = client
        return client

    def close_all(self) -> None:
        for c in self._clients.values():
            c.close()
        self._clients.clear()

    def list_all_tools(self) -> str:
        lines = []
        for name in self.servers():
            try:
                client = self.get_client(name)
                for t in client.list_tools():
                    tname = t.get("name", "?")
                    desc = (t.get("description") or "")[:120]
                    lines.append(f"[{name}] {tname}: {desc}")
            except Exception as e:
                lines.append(f"[{name}] error: {e}")
        return "\n".join(lines) or "(no MCP servers configured)"
