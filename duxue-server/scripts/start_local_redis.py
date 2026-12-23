"""Start the loopback-only development Redis without putting passwords in argv."""
import hashlib
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

from dotenv import dotenv_values, set_key
from redis import Redis
from redis.exceptions import ConnectionError


def start(root: Path) -> None:
    env = root / ".env"
    values = dotenv_values(env)
    if values.get("APP_ENV") != "test" or urlsplit(values.get("DATABASE_URL") or "").path != "/duxue-test":
        raise SystemExit("Only a test .env with duxue-test is allowed")
    port = 16380
    host = "127.0.0.1"
    local = values.get("REDIS_HOST") == host and values.get("REDIS_PORT") == str(port)
    password = (values.get("REDIS_PASSWORD") if local else None) or secrets.token_hex(24)
    client = Redis(host=host, port=port, db=1, username="duxue_test", password=password,
                   socket_connect_timeout=1, socket_timeout=2)
    with socket.socket() as probe:
        if probe.connect_ex((host, port)) == 0:
            if not local or values.get("REDIS_URL") or not client.ping():
                raise SystemExit("Local Redis port already in use; .env unchanged")
            return

    data = Path.home() / ".local" / "share" / "duxue" / "redis-test"
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest = hashlib.sha256(password.encode()).hexdigest()
    config = f"""bind {host}
port {port}
protected-mode yes
daemonize yes
pidfile redis.pid
logfile redis.log
appendonly yes
user default off
user duxue_test on #{digest} ~duxue:test:* &duxue:test:* &duxue:test:/1.celery.pidbox +@all -@dangerous +info
"""
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / ".env"
        staged.write_bytes(env.read_bytes())
        for key, value in dict(REDIS_HOST=host, REDIS_PORT=str(port), REDIS_USERNAME="duxue_test",
                               REDIS_PASSWORD=password, REDIS_DB="1", REDIS_URL="").items():
            set_key(str(staged), key, value, quote_mode="never")
        staged.chmod(0o600)
        subprocess.run(["redis-server", "-"], cwd=data, input=config, text=True, check=True)
        for _ in range(30):
            try:
                if client.ping():
                    os.replace(staged, env)
                    return
            except ConnectionError:
                time.sleep(0.1)
        raise SystemExit(f"Redis startup failed; see {data}/redis.log")


if __name__ == "__main__":
    start(Path(__file__).resolve().parents[1])
