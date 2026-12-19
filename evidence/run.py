#!/usr/bin/env python3
"""Behavioral harness for the PACKAGED af_cors middleware.

Adapted from the prototype harness
(~/workspace/proactivity/cors-self-register/run.py). The module
under test is the package's own src/http.af, copied into each app
build as src/Cors.af (the app variants import "./Cors").

Variants (same route table, see apps/):
  B_mw_last_pkg    endpoint members before middleware members,
                   packaged module (no delegation; unreachable for
                   /api/docs because the specific endpoint wins by
                   dispatch order)
  C_no_delegate_pkg  middleware members BEFORE endpoint members,
                   packaged module — control: the catch-all registers
                   first and shadows the user's OPTIONS /api/docs
  E_cors_after_endpoints_pkg  RECOMMENDED order: auth member,
                   endpoint members, cors member (cache would follow
                   in a real server) — the specific OPTIONS endpoint
                   wins by dispatch order, no delegation involved

Each server is bounded with setMaxConnections(64); the harness
sends its fixed request list, then terminates the process.
Raw request/response pairs land in evidence/<variant>.txt and a
pass/fail table prints to stdout (also evidence/verdicts.txt).

    python3 run.py
"""
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PKG_MODULE = ROOT.parent / "src" / "http.af"
AFLAT = Path.home() / "workspace/aflat-patch-0112/bin/aflat"
ORIGIN = ("Origin", "https://example.com")

# (case, method, path, headers, expect_status, must_contain, must_not_contain)
# Header checks are case-insensitive substring checks on the raw response.
REQUESTS = [
    ("2 grant GET preflight", "OPTIONS", "/api/packages",
     [ORIGIN, ("Access-Control-Request-Method", "GET")], "204",
     ["access-control-allow-origin: *", "access-control-allow-methods: get"], []),
    ("3 CRITICAL POST preflight same path", "OPTIONS", "/api/packages",
     [ORIGIN, ("Access-Control-Request-Method", "POST")], "204",
     [], ["access-control-allow-origin", "access-control-allow-methods"]),
    ("2b grant wildcard GET preflight", "OPTIONS", "/api/packages/foo",
     [ORIGIN, ("Access-Control-Request-Method", "GET")], "204",
     ["access-control-allow-origin: *"], []),
    ("3b CRITICAL wildcard POST preflight", "OPTIONS", "/api/packages/foo",
     [ORIGIN, ("Access-Control-Request-Method", "POST")], "204",
     [], ["access-control-allow-origin"]),
    ("4 untagged-only path preflight", "OPTIONS", "/api/keys",
     [ORIGIN, ("Access-Control-Request-Method", "POST")], "204",
     [], ["access-control-allow-origin"]),
    ("5 plain OPTIONS Allow synthesis", "OPTIONS", "/api/packages",
     [], "204", ["allow: get, post, options"], ["access-control-allow-origin"]),
    ("8a plain OPTIONS unknown path", "OPTIONS", "/nope",
     [], "501", ["x-auth-after: yes"], ["access-control-allow-origin"]),
    ("8b preflight unknown path", "OPTIONS", "/nope",
     [ORIGIN, ("Access-Control-Request-Method", "GET")], "501",
     [], ["access-control-allow-origin"]),
    ("7 ordinary GET tagged", "GET", "/api/packages",
     [], "200", ["access-control-allow-origin: *", "x-auth-after: yes"], []),
    ("7b GET tagged with Origin", "GET", "/api/packages",
     [ORIGIN], "200", ["access-control-allow-origin: *"], []),
    ("8c POST write no credential", "POST", "/api/packages",
     [ORIGIN], "401", [], ["access-control-allow-origin"]),
    ("8d POST write with credential", "POST", "/api/packages",
     [("Authorization", "Bearer test")], "201", [],
     ["access-control-allow-origin"]),
    ("6 specific OPTIONS preflight", "OPTIONS", "/api/docs",
     [ORIGIN, ("Access-Control-Request-Method", "GET")], None,
     [], []),  # variant-dependent, filled below
    ("6b specific OPTIONS plain", "OPTIONS", "/api/docs",
     [], None, [], []),
    ("8e GET unknown path (no hooks)", "GET", "/nope",
     [], "501", [], ["x-auth-after", "access-control-allow-origin"]),
    ("2c preflight with request-headers", "OPTIONS", "/api/packages",
     [ORIGIN, ("Access-Control-Request-Method", "GET"),
      ("Access-Control-Request-Headers", "content-type, x-custom")], "204",
     ["access-control-allow-origin: *",
      "access-control-allow-headers: content-type, x-custom"], []),
    ("2d lowercase preflight headers", "OPTIONS", "/api/packages",
     [("origin", "https://example.com"),
      ("access-control-request-method", "GET")], "204",
     ["access-control-allow-origin: *"], []),
    ("5b Origin but no request-method", "OPTIONS", "/api/packages",
     [ORIGIN], "204", ["allow: get, post, options"],
     ["access-control-allow-origin"]),
    ("5c request-method but no Origin", "OPTIONS", "/api/packages",
     [("Access-Control-Request-Method", "GET")], "204",
     ["allow: get, post, options"], ["access-control-allow-origin"]),
    ("7c GET untagged", "GET", "/health",
     [ORIGIN], "200", [], ["access-control-allow-origin"]),
]

USER_OPTIONS_WINS = {
    "6 specific OPTIONS preflight": ("200", ["x-user-options: yes", "user options"], []),
    "6b specific OPTIONS plain": ("200", ["x-user-options: yes"], []),
}

VARIANTS = {
    "B_mw_last_pkg": ("apps/app_mw_last.af", 18092, dict(USER_OPTIONS_WINS)),
    "C_no_delegate_pkg": ("apps/app_no_delegate.af", 18093, {
        # Control: user OPTIONS shadowed by the earlier catch-all.
        "6 specific OPTIONS preflight": ("204", ["access-control-allow-origin: *"],
                                         ["x-user-options"]),
        "6b specific OPTIONS plain": ("204", ["allow: get, options"],
                                      ["x-user-options"]),
    }),
    "E_cors_after_endpoints_pkg": ("apps/app_cors_after_endpoints.af", 18096,
                                   dict(USER_OPTIONS_WINS)),
}


def build(name, app_src):
    proj = ROOT / "build" / name
    (proj / "src").mkdir(parents=True, exist_ok=True)
    (proj / "bin").mkdir(parents=True, exist_ok=True)
    (proj / "aflat.cfg").write_text("[build]\nmain = main\n")
    (proj / "src/main.af").write_text((ROOT / app_src).read_text())
    # The packaged module under test, under the name the apps import.
    (proj / "src" / "Cors.af").write_text(PKG_MODULE.read_text())
    r = subprocess.run([str(AFLAT), "--no-cache", "build"], cwd=proj,
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(f"BUILD FAIL {name}\n{r.stdout}{r.stderr}")
        return None
    print(f"built {name}")
    return proj / "bin/a.out"


def send(port, method, path, headers):
    lines = [f"{method} {path} HTTP/1.1", "Host: localhost",
             "Content-Length: 0"] + [f"{k}: {v}" for k, v in headers]
    raw_req = "\r\n".join(lines) + "\r\n\r\n"
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(raw_req.encode())
        chunks = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    return raw_req, b"".join(chunks).decode("utf-8", "replace")


def run_variant(name, app_src, port, overrides):
    binary = build(name, app_src)
    if binary is None:
        return [f"{name}: BUILD FAILED"]
    proc = subprocess.Popen([str(binary)], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    verdicts, evidence = [], []
    try:
        time.sleep(1.0)
        if proc.poll() is not None:
            return [f"{name}: server exited early rc={proc.returncode} "
                    f"{proc.stdout.read()}"]
        for case, method, path, headers, status, must, must_not in REQUESTS:
            if case in overrides:
                status, must, must_not = overrides[case]
            raw_req, raw_resp = send(port, method, path, headers)
            evidence.append(f"=== case {case}\n--- request\n{raw_req}"
                            f"--- response\n{raw_resp}\n")
            got_status = raw_resp.split(" ", 2)[1] if " " in raw_resp else "?"
            low = raw_resp.lower()
            ok = got_status == status and all(m in low for m in must) \
                and all(m not in low for m in must_not)
            verdicts.append(f"{'PASS' if ok else 'FAIL'} [{name}] {case}: "
                            f"{method} {path} -> {got_status} (want {status})")
            if not ok:
                verdicts.append("  response was:\n" +
                                "\n".join("  " + ln for ln in raw_resp.splitlines()))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    (ROOT / f"{name}.txt").write_text("\n".join(evidence))
    return verdicts


def main():
    all_verdicts = []
    for name, (app, port, overrides) in VARIANTS.items():
        all_verdicts += run_variant(name, app, port, overrides)
    text = "\n".join(all_verdicts)
    print(text)
    (ROOT / "verdicts.txt").write_text(text + "\n")
    fails = [v for v in all_verdicts if v.startswith("FAIL") or "FAILED" in v]
    print(f"\n{len(all_verdicts) - len(fails)} checks, {len(fails)} failures")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
