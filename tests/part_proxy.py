"""The plain HTTP proxy: HTTPS goes through a CONNECT tunnel, settings, failures."""
import socket
import threading
import time

from harness import *


class FakeProxy:
    """a plain HTTP proxy: records every CONNECT and tunnels it to the test web server"""

    def __init__(self, port):
        self.port = port
        self.mode = "ok"
        self.lock = threading.Lock()
        self.conns = 0
        self.asks = []
        self.done = threading.Event()
        self.srv = socket.create_server(("127.0.0.1", port))
        self.srv.settimeout(0.2)
        threading.Thread(target=self._accept, daemon=True).start()

    def set_mode(self, mode):
        with self.lock:
            self.mode = mode

    def close(self):
        self.done.set()
        try:
            self.srv.close()
        except OSError:
            pass

    def _accept(self):
        while not self.done.is_set():
            try:
                c, _ = self.srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self.conns += 1
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        up = None
        try:
            c.settimeout(10)
            raw = b""
            while b"\r\n\r\n" not in raw and len(raw) < 8192:
                b = c.recv(1)
                if not b:
                    return
                raw += b
            lines = raw.decode("latin1").split("\r\n")
            request = lines[0]
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            with self.lock:
                mode = self.mode
            self.asks.append((request, headers.get("host", "")))
            if mode == "407":
                c.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            if mode == "drop":
                return
            parts = request.split()
            target = parts[1] if len(parts) > 1 else ""
            host, sep, port = target.rpartition(":")
            if not request.startswith("CONNECT ") or not sep or not port.isdigit():
                c.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            up = socket.create_connection(("127.0.0.1", WEB_PORT), timeout=10)
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            threading.Thread(target=self._pipe, args=(c, up), daemon=True).start()
            self._pipe(up, c)
        except OSError:
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass
            if up:
                try:
                    up.close()
                except OSError:
                    pass

    @staticmethod
    def _pipe(a, b):
        try:
            while True:
                d = a.recv(65536)
                if not d:
                    break
                b.sendall(d)
        except OSError:
            pass
        try:
            b.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def service_log(app):
    path = os.path.join(app, "..", "data", "store.log")
    return open(path, encoding="utf-8", errors="replace").read() if os.path.isfile(path) else ""


def proxy_main(certs):
    a = FakeProxy(FIRST + 6)
    b = FakeProxy(FIRST + 7)
    root, app = make_unit("unit-proxy", certs)
    proc = start_service(root)
    try:
        s = state()
        check("proxy: off and empty by default", s.get("proxy") == {"on": False, "host": "", "port": 0}, s.get("proxy"))
        add_repo("https://github.com/spappstore.json")
        r = api("/api/proxy?on=1&host=127.0.0.1&port=%d" % a.port, post=True)
        check("proxy: a host and port can be set", r == {"ok": True}, r)
        s = state()
        check("proxy: the state shows it on", s.get("proxy") == {"on": True, "host": "127.0.0.1", "port": a.port}, s.get("proxy"))
        s = job("/api/refresh")
        check("proxy: a repository is read through the proxy", s["repos"][0]["loaded"] and len(s["apps"]) == 1, s["repos"][0])
        asks = list(a.asks)
        check("proxy: CONNECT names the target host and port", any(q[0] == "CONNECT github.com:443 HTTP/1.1" for q in asks), asks[:4])
        check("proxy: the CONNECT Host header names the target", any(q[1] == "github.com:443" for q in asks), asks[:4])

        proc.terminate(); proc.wait()
        before = a.conns
        proc = start_service(root)
        s = state()
        check("proxy: the setting survives a restart", s.get("proxy") == {"on": True, "host": "127.0.0.1", "port": a.port}, s.get("proxy"))
        s = job("/api/refresh")
        check("proxy: and requests still go through it", s["repos"][0]["loaded"] and a.conns > before, (s["repos"][0], a.conns, before))

        r = api("/api/proxy?on=1&host=127.0.0.1&port=%d" % b.port, post=True)
        check("proxy: it can be changed to another port", r == {"ok": True}, r)
        before_a, before_b = a.conns, b.conns
        s = job("/api/refresh")
        check("proxy: the next request uses the new proxy", s["repos"][0]["loaded"] and b.conns > before_b and a.conns == before_a,
              (s["repos"][0], a.conns, before_a, b.conns, before_b))

        b.set_mode("407")
        s = job("/api/refresh")
        said = service_log(app)
        check("proxy: a 407 is reported, not passed off as loaded", not s["repos"][0]["loaded"] and "(HTTP 407)" in said and "user name and password" in said,
              s["repos"][0])
        b.set_mode("ok")
        s = job("/api/refresh")
        check("proxy: and it works again when the proxy answers", s["repos"][0]["loaded"] and len(s["apps"]) == 1, s["repos"][0])

        before = state()["proxy"]
        for what, path in (
            ("host", "/api/proxy?on=1&host=bad%20host&port=7890"),
            ("port", "/api/proxy?on=1&host=127.0.0.1&port=0"),
            ("high port", "/api/proxy?on=1&host=127.0.0.1&port=70000"),
        ):
            r = api(path, post=True)
            check("proxy: a bad %s is refused" % what, r.get("ok") is False and "error" in r, r)
        check("proxy: and what was saved is still what it was", state()["proxy"] == before, (before, state()["proxy"]))
        r = api("/api/proxy?on=0", post=True)
        s = state()
        check("proxy: off keeps the address for next time", r == {"ok": True} and s["proxy"] == {"on": False, "host": "127.0.0.1", "port": b.port}, s["proxy"])
        r = api("/api/proxy?on=1", post=True)
        s = state()
        check("proxy: it can be turned on again without the address again", r == {"ok": True} and s["proxy"] == {"on": True, "host": "127.0.0.1", "port": b.port}, s["proxy"])
        r = api("/api/proxy?on=0", post=True)
        check("proxy: and off once more", r == {"ok": True} and state()["proxy"]["on"] is False, r)
    finally:
        proc.terminate(); proc.wait()
        a.close()
        b.close()


def proxy_permit(certs):
    """the view registers the proxy host and port, not github.com:443"""
    c = FakeProxy(FIRST + 8)
    root, app = make_unit("unit-proxy-permit", certs)
    proc = start_service(root, "--permit-map", "SPAppstorePermitProxy")
    view = None
    try:
        state()
        add_repo("https://github.com/spappstore.json")
        r = api("/api/proxy?on=1&host=localhost&port=%d" % c.port, post=True)
        check("proxy permit: proxy host and port can be set", r == {"ok": True}, r)
        view = subprocess.Popen([PERMIT, "ok", "6", "SPAppstorePermitProxy"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(0.5)
        s = job("/api/refresh")
        out = view.communicate(timeout=30)[0]
        calls = [line for line in out.splitlines() if not line.startswith("#")]
        want = "connect https://localhost:%d/ 1 0 0" % c.port
        said = service_log(app)
        check("proxy permit: the view registers the proxy host and port", want in calls and not any("github.com" in line for line in calls), calls)
        check("proxy permit: the service learns the grant", ("permit: granted for localhost:%d" % c.port) in said, said[-500:])
        check("proxy permit: and the repository is read", s["repos"][0]["loaded"] and len(s["apps"]) == 1, s["repos"][0])
    finally:
        if view and view.poll() is None:
            view.terminate()
            view.wait()
        proc.terminate(); proc.wait()
        c.close()


def run(certs):
    repo = os.path.join(WORK, "repo")
    subprocess.check_call(REPO_TOOL + ["init", repo, "--name", "Proxy test"], **QUIET)
    subprocess.check_call(REPO_TOOL + ["add", repo, make_pkg(os.path.join(WORK, "hello"), 0x10, "Hello Test", 100)], **QUIET)
    serve_repo(repo, WEB_PORT, certs)
    proxy_main(certs)
    proxy_permit(certs)


if __name__ == "__main__":
    sys.exit(main())
