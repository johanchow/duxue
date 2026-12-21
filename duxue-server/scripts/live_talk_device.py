"""One synthetic LiveTalk over adb reverse. Never bind this fixture externally."""

import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import Principal, current_guardian_or_ward, get_db
from app.bootstrap.app import app
from app.bootstrap.live_talk import get_provider
from app.infrastructure.persistence.database import Base, engine
from app.infrastructure.persistence.models import ConversationThread, Guardian, User


def serve(client, thread_id):
    base = f"/v1/conversations/{thread_id}/live-talk"
    phone = "/v1/conversations/synthetic/live-talk"
    session = instance = None
    finished = False
    deadline = time.monotonic() + 240

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            nonlocal session, instance, finished, deadline
            length = int(self.headers.get("Content-Length", "0"))
            if length > 16000 or length < 0 or self.headers.get("Origin"):
                return self.send_error(400)
            if self.path == phone and not session:
                result = client.post(base, json=json.loads(self.rfile.read(length)))
                if result.is_success:
                    session = result.json()["session_id"]
            elif session and self.path == f"{phone}/{session}/join" and not instance:
                result = client.post(f"{base}/{session}/join")
                if result.is_success:
                    instance = result.json()["instance_id"]
                    deadline = time.monotonic() + 75
            elif instance and self.path == f"{phone}/{session}/messages":
                result = client.post(
                    f"{base}/{session}/messages",
                    json=json.loads(self.rfile.read(length)),
                )
            elif instance and self.path == f"{phone}/{session}/end":
                result = client.post(f"{base}/{session}/end")
                finished = result.is_success
            else:
                return self.send_error(404)
            self.send_response(result.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(result.content)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 1
        print(f"Port {server.server_port}", flush=True)
        try:
            while not finished and time.monotonic() < deadline:
                server.handle_request()
        finally:
            if instance and not finished:
                get_provider().stop(instance)


def main():
    if engine.url.database != "duxue-test" or os.getenv("APP_ENV") != "test":
        raise RuntimeError("Only the test database is allowed")
    if not os.getenv("LIVE_TALK_BOARD_AGENT_ID") or os.getenv(
        "LIVE_TALK_BOARD_AGENT_ID"
    ) != os.getenv("LIVE_TALK_UNRECORDED_AGENT_ID"):
        raise RuntimeError("Use a verified non-recording board agent")
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            schema = "live_talk_device_" + uuid4().hex
            conn.exec_driver_sql("CREATE SCHEMA " + schema)
            conn.exec_driver_sql("SET LOCAL search_path TO " + schema)
            Base.metadata.create_all(conn)
            with Session(
                bind=conn,
                join_transaction_mode="create_savepoint",
                expire_on_commit=False,
            ) as db:
                owner = str(uuid4())
                db.add(User(id=owner, type="guardian"))
                db.flush()
                db.add(Guardian(id=owner, email="device@example.test", name="test"))
                db.flush()
                thread = ConversationThread(guardian_id=owner)
                db.add(thread)
                db.commit()
                app.dependency_overrides[current_guardian_or_ward] = lambda: Principal(
                    owner, "guardian"
                )
                app.dependency_overrides[get_db] = lambda: db
                with TestClient(app) as client:
                    serve(client, thread.id)
        finally:
            app.dependency_overrides.clear()
            transaction.rollback()


if __name__ == "__main__":
    main()
