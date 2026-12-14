from __future__ import annotations

import io

import pytest
from fastapi import HTTPException

from app.bootstrap.settings import ConfigurationError, Settings
from app.infrastructure.storage.object_storage import S3Storage


class _FakeS3Error(Exception):
    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.response = {
            "Error": {"Code": code},
            "ResponseMetadata": {"HTTPStatusCode": status},
        }


class _FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}
        self.presigned_calls: list[dict] = []

    def generate_presigned_url(self, operation: str, *, Params: dict, ExpiresIn: int) -> str:
        self.presigned_calls.append({"operation": operation, "params": dict(Params), "expires_in": ExpiresIn})
        return f"https://s3.ap-southeast-1.amazonaws.com/{Params['Bucket']}/{Params['Key']}?sig=ok"

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        self.objects[(Bucket, Key)] = (Body, ContentType)

    def get_object(self, *, Bucket: str, Key: str) -> dict:
        if (Bucket, Key) not in self.objects:
            raise _FakeS3Error("NoSuchKey", 404)
        body, _ = self.objects[(Bucket, Key)]
        return {"Body": io.BytesIO(body)}

    def head_object(self, *, Bucket: str, Key: str) -> dict:
        if (Bucket, Key) not in self.objects:
            raise _FakeS3Error("404", 404)
        return {"ContentLength": len(self.objects[(Bucket, Key)][0])}

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        self.objects.pop((Bucket, Key), None)


def test_s3_storage_presigned_upload_and_immutable_header():
    fake = _FakeS3Client()
    store = S3Storage("duxue-sg-media", presign_expire_seconds=600, client=fake)

    url, expires, headers = store.upload_url("ward/1/a.jpg", "https://api.example.com", "image/jpeg")
    assert url.startswith("https://s3.ap-southeast-1.amazonaws.com/duxue-sg-media/ward/1/a.jpg")
    assert expires > 0
    assert headers == {"Content-Type": "image/jpeg"}
    assert fake.presigned_calls[-1]["expires_in"] == 600
    assert "IfNoneMatch" not in fake.presigned_calls[-1]["params"]

    url2, _, headers2 = store.upload_url("ward/1/frame.jpg", "https://api.example.com", "image/jpeg", immutable=True)
    assert url2.startswith("https://")
    assert headers2 == {"Content-Type": "image/jpeg", "If-None-Match": "*"}
    assert fake.presigned_calls[-1]["expires_in"] == 300
    assert fake.presigned_calls[-1]["params"]["IfNoneMatch"] == "*"


def test_s3_storage_read_write_exists_delete_and_limits():
    fake = _FakeS3Client()
    store = S3Storage("duxue-sg-media", client=fake)

    assert not store.exists("ward/1/x.png")
    with pytest.raises(FileNotFoundError):
        store.read_limited("ward/1/x.png", 1024)

    store.write_generated_png("ward/1/x.png", b"png-bytes")
    assert store.exists("ward/1/x.png")
    assert store.read_bytes("ward/1/x.png") == b"png-bytes"
    assert store.read_limited("ward/1/x.png", 9) == b"png-bytes"

    with pytest.raises(HTTPException) as exc:
        store.read_limited("ward/1/x.png", 4)
    assert exc.value.status_code == 413

    store.write_generated_audio("ward/1/a.mp3", b"mp3")
    assert fake.objects[("duxue-sg-media", "ward/1/a.mp3")][1] == "audio/mpeg"

    store.write_reviewed_photo("ward/1/p.jpg", b"jpg")
    assert fake.objects[("duxue-sg-media", "ward/1/p.jpg")][1] == "image/jpeg"

    store.delete("ward/1/x.png")
    assert not store.exists("ward/1/x.png")


def test_settings_accepts_s3_and_bedrock_without_dashscope_key():
    cfg = Settings(
        database_url="sqlite:///./test.db",
        secret_key="test-secret",
        redis_url="redis://127.0.0.1:6379/0",
        app_env="development",
        deploy_region="sg",
        storage_backend="s3",
        s3_region="ap-southeast-1",
        s3_bucket="duxue-sg-app",
        s3_camera_bucket="duxue-sg-cam",
        dashscope_api_key="",
        bedrock_enabled=True,
        bedrock_region="ap-southeast-1",
        default_ai_provider="bedrock",
    )
    assert cfg.storage_backend == "s3"
    assert cfg.default_ai_provider == "bedrock"


def test_settings_rejects_s3_missing_required_buckets():
    with pytest.raises(ConfigurationError) as exc:
        Settings(
            database_url="sqlite:///./test.db",
            secret_key="test-secret",
            redis_url="redis://127.0.0.1:6379/0",
            app_env="development",
            storage_backend="s3",
            s3_region="",
            s3_bucket="",
            s3_camera_bucket="",
            dashscope_api_key="sk-test",
        )
    message = str(exc.value)
    assert "S3_REGION" in message
    assert "S3_BUCKET_NAME" in message
    assert "S3_BUCKET_CAMERA" in message
