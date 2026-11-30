"""Create a dedicated local QA Guardian and one-time login proof; sends no messages."""

import argparse
import json
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def require_test_target(environment, database):
    if environment != "test" or database != "duxue-test":
        raise ValueError(
            "MathStage QA account creation requires APP_ENV=test and PostgreSQL duxue-test"
        )


def main():
    from app.api.v1.identity import _code_hash
    from app.bootstrap.settings import settings
    from app.infrastructure.persistence.database import SessionLocal, engine
    from app.infrastructure.persistence.models import EmailAuthChallenge, Guardian, User

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    require_test_target(settings.app_env, engine.url.database)
    if engine.dialect.name != "postgresql":
        raise ValueError("PostgreSQL required")
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve a private new output before creating test data.
    with output.open("x") as handle:
        output.chmod(0o600)
        owner = str(uuid4())
        email = "mathstage-qa-" + uuid4().hex[:12] + "@example.test"
        code = f"{secrets.randbelow(1000000):06d}"
        with SessionLocal() as db:
            db.add(User(id=owner, type="guardian"))
            db.flush()
            db.add(
                Guardian(
                    id=owner, email=email, name="MathStage 核心验收", role="guardian"
                )
            )
            now = datetime.now(timezone.utc)
            db.add(
                EmailAuthChallenge(
                    email=email,
                    code_hash=_code_hash(email, code),
                    request_ip_hash="mathstage-local-qa",
                    created_at=now,
                    expires_at=now + timedelta(minutes=30),
                    attempts=0,
                )
            )
            db.commit()
        json.dump({"owner_id": owner, "email": email, "code": code}, handle)
    print(
        json.dumps(
            {
                "database": engine.url.database,
                "test_owner_id": owner,
                "login_file": str(output),
            }
        )
    )


if __name__ == "__main__":
    main()
