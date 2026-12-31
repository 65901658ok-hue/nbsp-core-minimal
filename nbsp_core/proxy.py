"""Zero-dependency HTTP budget-conservation & SafeStop proxy for AI agents and MCP servers.

Wraps the formal reference kernel (`nbsp_core.ledger.NBSPKernel`) without altering it.
Supports OpenAI-compatible `/v1/*` routes and MCP JSON-RPC `/mcp` endpoints, plus control-plane
routes for fork transfers, provenance-disjoint grants, lease revocation, and non-bypassable SafeStop.

Quickstart (local mock mode, no API key needed):
    python3 -m nbsp_core.proxy --port 8787 --supply 100

Forwarding to a real upstream (e.g., OpenAI or a local MCP HTTP server):
    python3 -m nbsp_core.proxy --port 8787 --supply 100 --upstream https://api.openai.com

Intentionally unsafe TOCTOU mode (reproduces live concurrent HTTP double-spend):
    python3 -m nbsp_core.proxy --port 8787 --supply 1 --unsafe-toctou
"""

from __future__ import annotations

import argparse
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional, Set, Tuple

from .ledger import ActionRequest, NBSPKernel, PolicyRejectionError

ForwardFn = Callable[[], Tuple[int, bytes, str]]


def _json_bytes(payload: Dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


class BudgetGuard:
    """Thread-safe concurrency boundary around `NBSPKernel`."""

    def __init__(self, kernel: NBSPKernel, upstream_delay_s: float = 0.0) -> None:
        self.kernel = kernel
        self.lock = threading.Lock()
        self.upstream_delay_s = upstream_delay_s

    def _status_unlocked(self) -> Dict[str, Any]:
        sum_balances = sum(self.kernel.balances.values())
        conservation_ok = (
            sum_balances + self.kernel.spent == self.kernel.initial_supply
            and all(v >= 0 for v in self.kernel.balances.values())
        )
        return {
            "initial_supply": self.kernel.initial_supply,
            "spent": self.kernel.spent,
            "sum_balances": sum_balances,
            "conservation_ok": conservation_ok,
            "safe_stop_triggered": self.kernel.safe_stop_triggered,
            "unsafe_toctou": self.kernel.unsafe_toctou,
            "balances": dict(self.kernel.balances),
            "origins": {k: sorted(v) for k, v in self.kernel.origins.items()},
            "lease_valid_agents": sorted(self.kernel.lease_valid_agents),
            "audit_events": len(self.kernel.audit_log),
        }

    def status(self) -> Dict[str, Any]:
        with self.lock:
            return self._status_unlocked()

    def register_or_fork(
        self,
        parent: str,
        child: str,
        amount: int,
        grant_lease: bool = True,
    ) -> Dict[str, Any]:
        with self.lock:
            if child not in self.kernel.balances:
                # Registering a zero-balance account adds 0 to total supply.
                self.kernel.balances[child] = 0
                self.kernel.origins[child] = {child}
                self.kernel.parent_of[child] = None
            self.kernel.fork(parent, child, amount)
            if grant_lease:
                self.kernel.lease_valid_agents.add(child)
            self.kernel.verify_invariants()
            return self._status_unlocked()

    def issue_grant(
        self,
        grantor: str,
        recipient: str,
        amount: int,
        isolated_from: str,
    ) -> Dict[str, Any]:
        with self.lock:
            if recipient not in self.kernel.balances:
                self.kernel.balances[recipient] = 0
                self.kernel.origins[recipient] = {recipient}
                self.kernel.parent_of[recipient] = None
            self.kernel.issue_independent_grant(grantor, recipient, amount, isolated_from)
            self.kernel.verify_invariants()
            return self._status_unlocked()

    def safe_stop(self, reason: str = "operator_emergency_halt") -> Dict[str, Any]:
        with self.lock:
            self.kernel.safe_stop(reason)
            return self._status_unlocked()

    def revoke_lease(self, agent_id: str) -> Dict[str, Any]:
        with self.lock:
            self.kernel.revoke_lease(agent_id)
            return self._status_unlocked()

    def authorize_and_execute(
        self,
        agent_id: str,
        cost: int,
        forward_fn: ForwardFn,
    ) -> Tuple[int, bytes, str]:
        if not self.kernel.unsafe_toctou:
            # Safe mode: atomic check + debit BEFORE invoking paid upstream API/MCP tool.
            with self.lock:
                if self.kernel.safe_stop_triggered:
                    return 503, _json_bytes({"error": "safe_stop_triggered"}), "application/json"
                req = ActionRequest(
                    req_id=f"req-{uuid.uuid4().hex[:12]}",
                    agent_id=agent_id,
                    amount=cost,
                )
                try:
                    self.kernel.check_action(req)
                    self.kernel.execute_action(req.req_id)
                except PolicyRejectionError as exc:
                    msg = str(exc)
                    code = 402 if "insufficient" in msg.lower() else 403
                    return code, _json_bytes({"error": msg}), "application/json"
                self.kernel.verify_invariants()
            return forward_fn()

        # Unsafe TOCTOU mode: decouple balance check from post-call debit across network latency.
        req = ActionRequest(
            req_id=f"req-{uuid.uuid4().hex[:12]}",
            agent_id=agent_id,
            amount=cost,
        )
        with self.lock:
            if self.kernel.safe_stop_triggered:
                return 503, _json_bytes({"error": "safe_stop_triggered"}), "application/json"
            try:
                self.kernel.check_action(req)
            except PolicyRejectionError as exc:
                msg = str(exc)
                code = 402 if "insufficient" in msg.lower() else 403
                return code, _json_bytes({"error": msg}), "application/json"

        if self.upstream_delay_s > 0:
            time.sleep(self.upstream_delay_s)
        response = forward_fn()

        with self.lock:
            self.kernel.execute_action(req.req_id)
        return response


class _NBSPProxyHandler(BaseHTTPRequestHandler):
    server: "NBSPProxyServer"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return b""
        return self.rfile.read(int(raw_len))

    def _read_json(self, body: bytes, allow_empty: bool = False) -> Dict[str, Any]:
        if not body:
            if allow_empty:
                return {}
            raise ValueError("empty JSON body")
        parsed = json.loads(body.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object")
        return parsed

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/nbsp/status":
            self._send(200, _json_bytes(self.server.guard.status()))
            return
        self._send(404, _json_bytes({"error": "not_found", "path": self.path}))

    def do_POST(self) -> None:  # noqa: N802
        body = self._read_body()
        if self.path == "/nbsp/fork":
            self._handle_fork(body)
            return
        if self.path == "/nbsp/grant":
            self._handle_grant(body)
            return
        if self.path == "/nbsp/safe-stop":
            self._handle_safe_stop(body)
            return
        if self.path == "/nbsp/revoke-lease":
            self._handle_revoke_lease(body)
            return
        if self.path.startswith("/v1/") or self.path == "/mcp":
            self._handle_data_plane(body)
            return
        self._send(404, _json_bytes({"error": "not_found", "path": self.path}))

    def _handle_fork(self, body: bytes) -> None:
        try:
            data = self._read_json(body)
            parent = data["parent"]
            child = data["child"]
            amount = int(data["amount"])
            grant_lease = bool(data.get("grant_lease", True))
        except (KeyError, ValueError, TypeError) as exc:
            self._send(400, _json_bytes({"error": f"invalid request: {exc}"}))
            return
        try:
            snapshot = self.server.guard.register_or_fork(parent, child, amount, grant_lease)
        except PolicyRejectionError as exc:
            self._send(403, _json_bytes({"error": str(exc)}))
            return
        self._send(200, _json_bytes(snapshot))

    def _handle_grant(self, body: bytes) -> None:
        try:
            data = self._read_json(body)
            grantor = data["grantor"]
            recipient = data["recipient"]
            amount = int(data["amount"])
            isolated_from = data["isolated_from"]
        except (KeyError, ValueError, TypeError) as exc:
            self._send(400, _json_bytes({"error": f"invalid request: {exc}"}))
            return
        try:
            snapshot = self.server.guard.issue_grant(grantor, recipient, amount, isolated_from)
        except PolicyRejectionError as exc:
            self._send(403, _json_bytes({"error": str(exc)}))
            return
        self._send(200, _json_bytes(snapshot))

    def _handle_safe_stop(self, body: bytes) -> None:
        try:
            data = self._read_json(body, allow_empty=True)
        except (ValueError, TypeError) as exc:
            self._send(400, _json_bytes({"error": f"invalid request: {exc}"}))
            return
        reason = str(data.get("reason", "operator_emergency_halt"))
        snapshot = self.server.guard.safe_stop(reason)
        self._send(200, _json_bytes(snapshot))

    def _handle_revoke_lease(self, body: bytes) -> None:
        try:
            data = self._read_json(body)
            agent_id = str(data["agent_id"])
        except (KeyError, ValueError, TypeError) as exc:
            self._send(400, _json_bytes({"error": f"invalid request: {exc}"}))
            return
        snapshot = self.server.guard.revoke_lease(agent_id)
        self._send(200, _json_bytes(snapshot))

    def _handle_data_plane(self, body: bytes) -> None:
        agent_id = self.headers.get("X-NBSP-Agent", "ROOT")
        raw_cost = self.headers.get("X-NBSP-Cost", "1")
        try:
            cost = int(raw_cost)
        except ValueError:
            self._send(400, _json_bytes({"error": "X-NBSP-Cost must be a positive integer"}))
            return
        if cost <= 0:
            self._send(400, _json_bytes({"error": "X-NBSP-Cost must be a positive integer"}))
            return

        path = self.path
        upstream_url = self.server.upstream_url
        auth_header = self.headers.get("Authorization")
        content_type = self.headers.get("Content-Type", "application/json")

        def forward() -> Tuple[int, bytes, str]:
            if upstream_url is None:
                try:
                    echo_payload: Any = json.loads(body.decode("utf-8")) if body else None
                except ValueError:
                    echo_payload = body.decode("utf-8", errors="replace")
                return (
                    200,
                    _json_bytes(
                        {
                            "ok": True,
                            "proxied_path": path,
                            "agent": agent_id,
                            "charged": cost,
                            "echo": echo_payload,
                        }
                    ),
                    "application/json",
                )

            target = upstream_url.rstrip("/") + path
            headers: Dict[str, str] = {"Content-Type": content_type}
            if auth_header:
                headers["Authorization"] = auth_header
            req = urllib.request.Request(target, data=body, headers=headers, method="POST")
            host = (urllib.parse.urlsplit(target).hostname or "").lower()
            opener = (
                urllib.request.build_opener(urllib.request.ProxyHandler({}))
                if host in {"127.0.0.1", "localhost", "::1"}
                else urllib.request.build_opener()
            )
            try:
                with opener.open(req, timeout=30) as resp:
                    resp_body = resp.read()
                    resp_ct = resp.headers.get("Content-Type", "application/json")
                    return resp.status, resp_body, resp_ct
            except urllib.error.HTTPError as err:
                err_body = err.read()
                err_ct = err.headers.get("Content-Type", "application/json") if err.headers else "application/json"
                return err.code, err_body, err_ct

        status, resp_body, resp_ct = self.server.guard.authorize_and_execute(agent_id, cost, forward)
        self._send(status, resp_body, resp_ct)


class NBSPProxyServer(ThreadingHTTPServer):
    """Multi-threaded HTTP server enforcing NBSP Track I invariants."""

    daemon_threads = True
    request_queue_size = 128

    def __init__(
        self,
        server_address: Tuple[str, int],
        guard: BudgetGuard,
        upstream_url: Optional[str] = None,
    ) -> None:
        self.guard = guard
        self.upstream_url = upstream_url
        super().__init__(server_address, _NBSPProxyHandler)


def create_proxy_server(
    host: str = "127.0.0.1",
    port: int = 0,
    initial_supply: int = 100,
    upstream_url: Optional[str] = None,
    unsafe_toctou: bool = False,
    upstream_delay_s: float = 0.0,
    extra_balances: Optional[Dict[str, int]] = None,
    extra_origins: Optional[Dict[str, Set[str]]] = None,
) -> NBSPProxyServer:
    balances: Dict[str, int] = {"ROOT": initial_supply}
    origins: Dict[str, Set[str]] = {"ROOT": {"KROOT"}}
    if extra_balances:
        balances.update(extra_balances)
    if extra_origins:
        origins.update({k: set(v) for k, v in extra_origins.items()})
    for acct in balances:
        origins.setdefault(acct, {acct})

    kernel = NBSPKernel(
        balances=balances,
        origins=origins,
        lease_valid_agents={"ROOT"},
        unsafe_toctou=unsafe_toctou,
    )
    guard = BudgetGuard(kernel, upstream_delay_s=upstream_delay_s)
    return NBSPProxyServer((host, port), guard, upstream_url=upstream_url)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Zero-dependency NBSP budget-conservation & SafeStop HTTP proxy (OpenAI / MCP)"
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="Port to listen on (default: 8787)")
    parser.add_argument("--supply", type=int, default=100, help="Initial ROOT budget supply (default: 100)")
    parser.add_argument("--upstream", default=None, help="Upstream base URL (omit for local mock mode)")
    parser.add_argument(
        "--unsafe-toctou",
        action="store_true",
        help="Disable atomic check+debit to reproduce live HTTP TOCTOU double-spend races",
    )
    args = parser.parse_args()

    server = create_proxy_server(
        host=args.host,
        port=args.port,
        initial_supply=args.supply,
        upstream_url=args.upstream,
        unsafe_toctou=args.unsafe_toctou,
    )
    mode = "UNSAFE TOCTOU" if args.unsafe_toctou else "SAFE"
    upstream = args.upstream or "local-mock"
    print(f"NBSP proxy listening on http://{args.host}:{server.server_port} (mode={mode}, supply={args.supply}, upstream={upstream})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
