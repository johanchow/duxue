"""Exercise the CN ingress templates with a loopback-only Nginx and mock upstream."""
import http.client
import http.server
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Echo(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.path.encode())


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def check(work, upstream):
    plain, tls = free_port(), free_port()
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
        "-subj", "/CN=duxuelai.xyz", "-addext",
        "subjectAltName=DNS:duxuelai.xyz,DNS:*.duxuelai.xyz,IP:127.0.0.1",
        "-keyout", "test.key", "-out", "test.pem",
    ], cwd=work, check=True, stderr=subprocess.DEVNULL)
    cfg = """daemon off; pid nginx.pid; error_log stderr;
events {}
http {
access_log off;
client_body_temp_path body; proxy_temp_path proxy; fastcgi_temp_path fastcgi;
uwsgi_temp_path uwsgi; scgi_temp_path scgi;
"""
    for service, name, port, domain in [
        ("server", "api", 8000, "duxuelai.xyz"),
        ("web", "create", 3031, "duxuelai.xyz"),
        ("admin", "admin", 3021, "admin.duxuelai.xyz"),
    ]:
        text = (ROOT / f"duxue-{service}/deploy/{name}.nginx.conf").read_text()
        text = text.replace(f"/etc/letsencrypt/live/{domain}/fullchain.pem", "test.pem")
        text = text.replace(f"/etc/letsencrypt/live/{domain}/privkey.pem", "test.key")
        text = text.replace("/var/www/duxue-maintenance/active", str(work / "active"))
        text = text.replace(f"127.0.0.1:{port}", f"127.0.0.1:{upstream}")
        for line in text.splitlines():
            if line.strip().startswith("listen [::]"):
                continue
            line = line.replace("listen 80;", f"listen 127.0.0.1:{plain};")
            line = line.replace("listen 443 ssl;", f"listen 127.0.0.1:{tls} ssl;")
            if line.strip().startswith("listen ") and "listen 127.0.0.1:" not in line:
                raise ValueError("Non-loopback listener in test")
            cfg += line + "\n"
    (work / "test.conf").write_text(cfg + "}\n")
    args = ["nginx", "-e", "stderr", "-p", f"{work}/", "-c", "test.conf"]
    subprocess.run([*args, "-t"], check=True)
    context = ssl.create_default_context(cafile=str(work / "test.pem"))

    def request(domain, path, expected, body=None):
        conn = http.client.HTTPSConnection("127.0.0.1", tls, context=context, timeout=3)
        try:
            conn.request("GET", path, headers={"Host": domain})
            response = conn.getresponse()
            assert response.status == expected, (domain, path, response.status)
            if body is not None:
                assert response.read().decode() == body
        finally:
            conn.close()

    with subprocess.Popen(args) as proc:
        try:
            for _ in range(50):
                try:
                    request("duxuelai.xyz", "/api/readyz", 200, "/readyz")
                    break
                except ConnectionRefusedError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("Nginx did not start")
            for status in (200, 503, 200):
                if status == 503:
                    (work / "active").touch()
                else:
                    (work / "active").unlink(missing_ok=True)
                request("duxuelai.xyz", "/api/readyz", status)
                request("create.duxuelai.xyz", "/", status)
                request("admin.duxuelai.xyz", "/api/health", status)
                request("admin.duxuelai.xyz", "/api/internal/probe", 404)
        finally:
            proc.terminate()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, http.server.HTTPServer(("127.0.0.1", 0), Echo) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            check(Path(tmp), server.server_port)
        finally:
            server.shutdown()
