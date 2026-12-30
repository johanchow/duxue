"""Start the loopback-only development Redis without putting passwords in argv."""
import argparse
import hashlib
import os
import secrets
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values, set_key
from redis import Redis
from redis.exceptions import ConnectionError

HOST = "127.0.0.1"
PORT = 16380
ACL_RULES = "~duxue:test:* &* +@all -@dangerous +info"


def _render_config(digest: str) -> str:
    return f"""bind {HOST}
port {PORT}
protected-mode yes
daemonize yes
pidfile redis.pid
logfile redis.log
appendonly yes
user default off
user duxue_test on #{digest} {ACL_RULES}
"""


def _config_fingerprint() -> str:
    return hashlib.sha256(_render_config("template").encode()).hexdigest()


def _port_open(host: str, port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex((host, port)) == 0


def _stop_managed_redis(data: Path) -> None:
    pid_file = data / "redis.pid"
    if not pid_file.exists():
        raise SystemExit(f"Local Redis config changed but {pid_file} is missing; stop port {PORT} manually and retry")
    try:
        pid = int(pid_file.read_text().strip())
    except ValueError as exc:
        raise SystemExit(f"Invalid PID in {pid_file}; stop port {PORT} manually and retry") from exc
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    for _ in range(50):
        if not _port_open(HOST, PORT):
            return
        time.sleep(0.1)
    raise SystemExit(f"Timed out stopping local Redis pid={pid} on {HOST}:{PORT}")


def start(root: Path, *, restart: bool = False) -> None:
    env = root / ".env"
    values = dotenv_values(env)
    if values.get("APP_ENV") != "test" or urlsplit(values.get("DATABASE_URL") or "").path != "/duxue-test":
        raise SystemExit("Only a test .env with duxue-test is allowed")
    local = values.get("REDIS_HOST") == HOST and values.get("REDIS_PORT") == str(PORT)
    password = (values.get("REDIS_PASSWORD") if local else None) or secrets.token_hex(24)
    client = Redis(host=HOST, port=PORT, db=1, username="duxue_test", password=password,
                   socket_connect_timeout=1, socket_timeout=2)
    data = Path.home() / ".local" / "share" / "duxue" / "redis-test"
    fingerprint_file = data / "redis.config.sha256"
    expected_fingerprint = _config_fingerprint()

    if _port_open(HOST, PORT):
        if not local or values.get("REDIS_URL") or not client.ping():
            raise SystemExit("Local Redis port already in use; .env unchanged")
        current_fingerprint = fingerprint_file.read_text().strip() if fingerprint_file.exists() else ""
        if not restart and current_fingerprint == expected_fingerprint:
            return
        _stop_managed_redis(data)

    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest = hashlib.sha256(password.encode()).hexdigest()
    config = _render_config(digest)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / ".env"
        staged.write_bytes(env.read_bytes())
        for key, value in {
            "REDIS_HOST": HOST,
            "REDIS_PORT": str(PORT),
            "REDIS_USERNAME": "duxue_test",
            "REDIS_PASSWORD": password,
            "REDIS_DB": "1",
            "REDIS_URL": "",
        }.items():
            set_key(str(staged), key, value, quote_mode="never")
        staged.chmod(0o600)
        subprocess.run(["redis-server", "-"], cwd=data, input=config, text=True, check=True)
        for _ in range(30):
            try:
                if client.ping():
                    os.replace(staged, env)
                    fingerprint_file.write_text(f"{expected_fingerprint}\n")
                    return
            except ConnectionError:
                time.sleep(0.1)
        raise SystemExit(f"Redis startup failed; see {data}/redis.log")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ensure loopback-only local test Redis is running with current ACL.")
    parser.add_argument("--restart", action="store_true", help="Restart local Redis even if config fingerprint matches")
    args = parser.parse_args()
    start(Path(__file__).resolve().parents[1], restart=args.restart)
