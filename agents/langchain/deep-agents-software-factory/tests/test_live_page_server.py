"""The browser page only answers its own origin: other websites can't start paid runs or click
Approve, and DNS rebinding can't read it. No model calls: the one accepted run is a replay."""
import http.client
import json
import threading
import time
from http.server import ThreadingHTTPServer

import pytest

import app


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    deadline = time.time() + 5
    while app.RUN.running and time.time() < deadline:  # let a started replay finish (speed 1000: well under 1s)
        time.sleep(0.05)


def request(port, method, path, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest(method, path, skip_host=True)
    for k, v in (headers or {}).items():
        conn.putheader(k, v)
    data = json.dumps(body).encode() if body is not None else b""
    conn.putheader("Content-Length", str(len(data)))
    conn.endheaders(data)
    status = conn.getresponse().status
    conn.close()
    return status


def test_own_page_is_served(server):
    assert request(server, "GET", "/api/info", {"Host": f"127.0.0.1:{server}"}) == 200
    assert request(server, "GET", "/api/info", {"Host": f"localhost:{server}"}) == 200


def test_foreign_host_is_refused(server):
    assert request(server, "GET", "/api/info", {"Host": f"attacker.example:{server}"}) == 403


def test_cross_site_posts_are_refused(server):
    host = {"Host": f"127.0.0.1:{server}"}
    # a "simple" cross-site request: text/plain needs no CORS preflight
    assert request(server, "POST", "/api/run", {**host, "Content-Type": "text/plain"}, {"mode": "factory"}) == 403
    assert request(server, "POST", "/api/run", {**host, "Content-Type": "application/json",
                                                "Origin": "https://attacker.example"}, {"mode": "factory"}) == 403
    assert request(server, "POST", "/api/approve", {**host, "Content-Type": "text/plain"},
                   {"issue": "ISSUE-3", "approved": True}) == 403


def test_same_origin_json_post_is_accepted(server):
    assert request(server, "POST", "/api/run", {"Host": f"127.0.0.1:{server}", "Content-Type": "application/json",
                                                "Origin": f"http://127.0.0.1:{server}"},
                   {"mode": "replay", "speed": 1000}) == 200
