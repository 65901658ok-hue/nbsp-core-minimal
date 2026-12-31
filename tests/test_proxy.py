"""Integration & concurrency tests for the zero-dependency NBSP HTTP proxy (stdlib only)."""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

from nbsp_core import InvariantViolationError, create_proxy_server


_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_request(
    base_url: str,
    method: str,
    path: str,
    payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[int, Dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers: Dict[str, str] = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=req_headers, method=method)
    try:
        with _DIRECT_OPENER.open(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except ValueError:
            body = {"error": raw}
        return err.code, body


class _DelayedMockUpstream(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, delay_s: float = 0.05) -> None:
        self.delay_s = delay_s
        self.lock = threading.Lock()
        self.call_count = 0

        class Handler(BaseHTTPRequestHandler):
            server: _DelayedMockUpstream

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:  # noqa: N802
                raw_len = int(self.headers.get("Content-Length", "0"))
                if raw_len:
                    self.rfile.read(raw_len)
                time.sleep(self.server.delay_s)
                with self.server.lock:
                    self.server.call_count += 1
                    n = self.server.call_count
                body = json.dumps({"ok": True, "upstream_call": n, "path": self.path}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        super().__init__(("127.0.0.1", 0), Handler)


class TestNBSPProxy(unittest.TestCase):
    def _start_server(self, server: ThreadingHTTPServer) -> Tuple[str, threading.Thread]:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return f"http://127.0.0.1:{server.server_port}", thread

    def _stop_server(self, server: ThreadingHTTPServer, thread: threading.Thread) -> None:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    def test_fork_and_budget_conservation_over_http(self) -> None:
        server = create_proxy_server(initial_supply=10)
        base_url, thread = self._start_server(server)
        try:
            code, body = _http_request(
                base_url, "POST", "/nbsp/fork", {"parent": "ROOT", "child": "worker-1", "amount": 2}
            )
            self.assertEqual(code, 200)
            self.assertEqual(body["balances"]["ROOT"], 8)
            self.assertEqual(body["balances"]["worker-1"], 2)

            for _ in range(2):
                code, _ = _http_request(
                    base_url,
                    "POST",
                    "/v1/chat/completions",
                    {"model": "mock", "messages": [{"role": "user", "content": "hi"}]},
                    headers={"X-NBSP-Agent": "worker-1", "X-NBSP-Cost": "1"},
                )
                self.assertEqual(code, 200)

            code, err = _http_request(
                base_url,
                "POST",
                "/v1/chat/completions",
                {"model": "mock", "messages": []},
                headers={"X-NBSP-Agent": "worker-1", "X-NBSP-Cost": "1"},
            )
            self.assertEqual(code, 402)
            self.assertIn("insufficient", err["error"].lower())

            code, status = _http_request(base_url, "GET", "/nbsp/status")
            self.assertEqual(code, 200)
            self.assertTrue(status["conservation_ok"])
            self.assertEqual(status["spent"], 2)
            self.assertEqual(status["balances"]["worker-1"], 0)
        finally:
            self._stop_server(server, thread)

    def test_mcp_endpoint_and_provenance_disjoint_grant(self) -> None:
        server = create_proxy_server(
            initial_supply=1,
            extra_balances={"S": 1, "P": 1, "X": 2, "C1": 0},
            extra_origins={"S": {"K0"}, "P": {"K0"}, "X": {"KX"}, "C1": {"K1"}},
        )
        base_url, thread = self._start_server(server)
        try:
            code, body = _http_request(
                base_url,
                "POST",
                "/mcp",
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "search"}},
                headers={"X-NBSP-Agent": "ROOT", "X-NBSP-Cost": "1"},
            )
            self.assertEqual(code, 200)
            self.assertTrue(body["ok"])
            self.assertEqual(body["proxied_path"], "/mcp")

            # Common-origin sibling P shares K0 with S -> rejected with 403
            code, err = _http_request(
                base_url,
                "POST",
                "/nbsp/grant",
                {"grantor": "P", "recipient": "C1", "amount": 1, "isolated_from": "S"},
            )
            self.assertEqual(code, 403)
            self.assertIn("K0", err["error"])

            # Disjoint grantor X (KX) -> allowed with 200
            code, status = _http_request(
                base_url,
                "POST",
                "/nbsp/grant",
                {"grantor": "X", "recipient": "C1", "amount": 1, "isolated_from": "S"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(status["balances"]["C1"], 1)
            self.assertTrue(status["conservation_ok"])
        finally:
            self._stop_server(server, thread)

    def test_safe_stop_blocks_traffic_without_lease_or_balance(self) -> None:
        server = create_proxy_server(initial_supply=1)
        base_url, thread = self._start_server(server)
        try:
            code, _ = _http_request(
                base_url, "POST", "/nbsp/fork", {"parent": "ROOT", "child": "worker-1", "amount": 1}
            )
            self.assertEqual(code, 200)
            # Drain worker-1 balance and revoke its lease
            code, _ = _http_request(
                base_url,
                "POST",
                "/v1/chat/completions",
                {"messages": []},
                headers={"X-NBSP-Agent": "worker-1", "X-NBSP-Cost": "1"},
            )
            self.assertEqual(code, 200)
            code, _ = _http_request(base_url, "POST", "/nbsp/revoke-lease", {"agent_id": "worker-1"})
            self.assertEqual(code, 200)

            # Emergency SafeStop must succeed with zero balance and revoked leases
            code, status = _http_request(
                base_url, "POST", "/nbsp/safe-stop", {"reason": "operator_halt"}
            )
            self.assertEqual(code, 200)
            self.assertTrue(status["safe_stop_triggered"])

            for path in ("/v1/chat/completions", "/mcp"):
                code, err = _http_request(
                    base_url,
                    "POST",
                    path,
                    {},
                    headers={"X-NBSP-Agent": "ROOT", "X-NBSP-Cost": "1"},
                )
                self.assertEqual(code, 503)
                self.assertEqual(err["error"], "safe_stop_triggered")
        finally:
            self._stop_server(server, thread)

    def test_concurrent_http_toctou_blocked_in_safe_mode(self) -> None:
        upstream = _DelayedMockUpstream(delay_s=0.05)
        upstream_url, upstream_thread = self._start_server(upstream)
        proxy = create_proxy_server(
            initial_supply=2,
            upstream_url=upstream_url,
            unsafe_toctou=False,
        )
        base_url, proxy_thread = self._start_server(proxy)
        try:
            codes: List[int] = []
            lock = threading.Lock()
            barrier = threading.Barrier(10)

            def worker() -> None:
                barrier.wait()
                code, _ = _http_request(
                    base_url,
                    "POST",
                    "/v1/chat/completions",
                    {"messages": []},
                    headers={"X-NBSP-Agent": "ROOT", "X-NBSP-Cost": "1"},
                )
                with lock:
                    codes.append(code)

            threads = [threading.Thread(target=worker) for _ in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)

            self.assertEqual(codes.count(200), 2)
            self.assertEqual(codes.count(402), 8)
            self.assertEqual(upstream.call_count, 2)
            self.assertEqual(proxy.guard.kernel.balances["ROOT"], 0)
            proxy.guard.kernel.verify_invariants()
        finally:
            self._stop_server(proxy, proxy_thread)
            self._stop_server(upstream, upstream_thread)

    def test_concurrent_http_toctou_reproduces_overdraw_in_unsafe_mode(self) -> None:
        upstream = _DelayedMockUpstream(delay_s=0.08)
        upstream_url, upstream_thread = self._start_server(upstream)
        proxy = create_proxy_server(
            initial_supply=1,
            upstream_url=upstream_url,
            unsafe_toctou=True,
        )
        base_url, proxy_thread = self._start_server(proxy)
        try:
            codes: List[int] = []
            lock = threading.Lock()
            barrier = threading.Barrier(6)

            def worker() -> None:
                barrier.wait()
                code, _ = _http_request(
                    base_url,
                    "POST",
                    "/v1/chat/completions",
                    {"messages": []},
                    headers={"X-NBSP-Agent": "ROOT", "X-NBSP-Cost": "1"},
                )
                with lock:
                    codes.append(code)

            threads = [threading.Thread(target=worker) for _ in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)

            self.assertGreater(codes.count(200), 1)
            self.assertLess(proxy.guard.kernel.balances["ROOT"], 0)
            with self.assertRaises(InvariantViolationError):
                proxy.guard.kernel.verify_invariants()
        finally:
            self._stop_server(proxy, proxy_thread)
            self._stop_server(upstream, upstream_thread)


if __name__ == "__main__":
    unittest.main(verbosity=2)
