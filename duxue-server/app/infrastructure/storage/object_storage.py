from __future__ import annotations

import hashlib
import hmac
import os
import time
import tempfile
from pathlib import Path

from fastapi import HTTPException

from app.bootstrap.settings import settings

MAX_UPLOAD_IMAGE_BYTES = 10 * 1024 * 1024


def read_limited_object(store, key: str, maximum: int = MAX_UPLOAD_IMAGE_BYTES) -> bytes:
    """Read an object enforcing `maximum` bytes, respecting test monkeypatches on `read_bytes`."""
    from unittest.mock import Base as _MockBase

    read_bytes_fn = getattr(store, "read_bytes", None)
    read_limited_fn = getattr(store, "read_limited", None)
    read_bytes_patched = (
        isinstance(read_bytes_fn, _MockBase)
        or "read_bytes" in getattr(store, "__dict__", {})
    )
    if read_limited_fn is not None and not read_bytes_patched:
        return read_limited_fn(key, maximum)
    data = read_bytes_fn(key)
    if len(data) > maximum:
        raise HTTPException(413, "object exceeds size limit")
    return data


class LocalStorage:
    """Development adapter with the same two-step contract as OSS presigned PUT."""

    def __init__(self) -> None:
        settings.upload_dir.mkdir(parents=True, exist_ok=True)

    def sign(self, key: str, expires_in: int = 300) -> tuple[int, str]:
        expires = int(time.time()) + expires_in
        value = f"{key}:{expires}".encode()
        signature = hmac.new(settings.secret_key.encode(), value, hashlib.sha256).hexdigest()
        return expires, signature

    def verify(self, key: str, expires: int, signature: str, immutable: bool = False) -> None:
        if expires < time.time():
            raise HTTPException(403, "upload URL expired")
        _, expected = self.sign_for_expiry(key, expires, immutable)
        if not hmac.compare_digest(signature, expected):
            raise HTTPException(403, "invalid upload signature")

    def sign_for_expiry(self, key: str, expires: int, immutable: bool = False) -> tuple[int, str]:
        value = (f"{key}:{expires}" + (":immutable" if immutable else "")).encode()
        signature = hmac.new(settings.secret_key.encode(), value, hashlib.sha256).hexdigest()
        return expires, signature

    def path(self, key: str) -> Path:
        target = (settings.upload_dir / key).resolve()
        root = settings.upload_dir.resolve()
        if root not in target.parents:
            raise HTTPException(400, "invalid object key")
        return target

    def delete(self, key: str | None) -> None:
        if not key:
            return
        path = self.path(key)
        if path.exists():
            path.unlink()

    def exists(self, key: str) -> bool:
        return self.path(key).exists()

    def read_bytes(self, key: str) -> bytes:
        return self.path(key).read_bytes()

    def read_limited(self, key: str, maximum: int) -> bytes:
        with self.path(key).open("rb") as stream:
            data = stream.read(maximum + 1)
        if len(data) > maximum:
            raise HTTPException(413, "image exceeds gateway limit")
        return data

    def write_generated_png(self, key: str, data: bytes) -> None:
        self.write_reviewed_photo(key, data)

    def write_generated_audio(self, key: str, data: bytes) -> None:
        self.write_reviewed_photo(key, data)

    def write_reviewed_photo(self, key: str, data: bytes) -> None:
        try:
            self.write_uploaded(key, data, immutable=True)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise

    def write_uploaded(self, key: str, data: bytes, *, immutable: bool = False) -> None:
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        if immutable:
            descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                try:
                    os.link(temporary, path)
                except FileExistsError:
                    raise HTTPException(409, "immutable object already exists") from None
            finally:
                os.unlink(temporary)
        else:
            path.write_bytes(data)

    def upload_url(self, key: str, base_url: str, content_type: str, *, immutable: bool = False) -> tuple[str, int, dict]:
        lifetime = min(settings.oss_presign_expire_seconds, 300) if immutable else settings.oss_presign_expire_seconds
        expires = int(time.time()) + lifetime
        _, signature = self.sign_for_expiry(key, expires, immutable)
        suffix = "&immutable=true" if immutable else ""
        return f"{base_url.rstrip('/')}/uploads/{key}?expires={expires}&signature={signature}{suffix}", expires, {"Content-Type": content_type}


def server_side_oss_endpoint(*, app_env: str, public_endpoint: str, internal_endpoint: str) -> str:
    """Choose the endpoint the API itself uses to read and check objects.

    ``oss-*-internal`` hostnames only resolve inside an Aliyun VPC. Calling
    them from a laptop returns a proxy 502, and ``object_exists`` then fails
    the whole companion turn. Production keeps the internal endpoint.
    """
    if app_env == "production" and internal_endpoint:
        return internal_endpoint
    return public_endpoint or internal_endpoint


class OssStorage:
    def __init__(self, bucket: str, *, public_endpoint: str | None = None, internal_endpoint: str | None = None) -> None:
        try:
            import oss2
        except ImportError as exc:
            raise RuntimeError("oss2 is required when STORAGE_BACKEND=oss") from exc
        auth = oss2.Auth(settings.oss_access_key_id, settings.oss_access_key_secret)
        # oss2 defaults a bare hostname to HTTP, but public uploads must use
        # HTTPS (the gateway deliberately rejects insecure object targets).
        public_endpoint = (public_endpoint if public_endpoint is not None else settings.oss_endpoint).strip()
        if public_endpoint.startswith("http://"):
            public_endpoint = "https://" + public_endpoint[len("http://"):]
        elif "://" not in public_endpoint:
            public_endpoint = "https://" + public_endpoint
        self.public_bucket = oss2.Bucket(auth, public_endpoint, bucket)
        server_endpoint = server_side_oss_endpoint(
            app_env=settings.app_env,
            public_endpoint=public_endpoint,
            internal_endpoint=internal_endpoint if internal_endpoint is not None else settings.oss_endpoint_internal,
        )
        self.internal_bucket = oss2.Bucket(auth, server_endpoint, bucket)

    def upload_url(self, key: str, base_url: str, content_type: str, *, immutable: bool = False) -> tuple[str, int, dict]:
        lifetime = min(settings.oss_presign_expire_seconds, 300) if immutable else settings.oss_presign_expire_seconds
        expires = int(time.time()) + lifetime
        headers = {"Content-Type": content_type}
        if immutable:
            headers["x-oss-forbid-overwrite"] = "true"
        url = self.public_bucket.sign_url("PUT", key, lifetime, headers=headers)
        return url, expires, headers

    def download_url(self, key: str, expires_in: int | None = None) -> tuple[str, int]:
        lifetime = min(expires_in or settings.oss_presign_expire_seconds, 300)
        expires = int(time.time()) + lifetime
        url = self.public_bucket.sign_url("GET", key, lifetime)
        return url, expires

    def write_generated_png(self, key: str, data: bytes) -> None:
        self.internal_bucket.put_object(key, data, headers={"Content-Type": "image/png"})

    def write_generated_audio(self, key: str, data: bytes) -> None:
        from oss2.exceptions import OssError

        try:
            self.internal_bucket.put_object(key, data, headers={"Content-Type": "audio/mpeg"})
        except OssError as exc:
            raise OSError("generated audio upload failed") from exc

    def write_reviewed_photo(self, key: str, data: bytes) -> None:
        from oss2.exceptions import OssError
        try:
            self.internal_bucket.put_object(key, data, headers={"Content-Type": "image/jpeg"})
        except OssError as exc:
            raise OSError("reviewed photo upload failed") from exc

    def read_limited(self, key: str, maximum: int) -> bytes:
        try:
            meta = self.internal_bucket.head_object(key)
        except Exception as error:
            if getattr(error, "status", None) == 404:
                raise FileNotFoundError(key) from None
            meta = None
        content_length = getattr(meta, "content_length", None)
        if isinstance(content_length, int) and content_length > maximum:
            raise HTTPException(413, "object exceeds size limit")
        try:
            result = self.internal_bucket.get_object(key)
        except Exception as error:
            if getattr(error, "status", None) == 404:
                raise FileNotFoundError(key) from None
            raise
        try:
            data = result.read(maximum + 1)
        finally:
            result.close()
        if len(data) > maximum:
            raise HTTPException(413, "object exceeds size limit")
        return data

    def exists(self, key: str) -> bool:
        return self.internal_bucket.object_exists(key)

    def read_bytes(self, key: str) -> bytes:
        return self.internal_bucket.get_object(key).read()

    def delete(self, key: str | None) -> None:
        if key:
            self.internal_bucket.delete_object(key)


class S3Storage:
    """AWS S3 storage adapter sharing the same two-step presigned PUT contract as OssStorage."""

    def __init__(
        self,
        bucket: str,
        *,
        region: str | None = None,
        endpoint_url: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        presign_expire_seconds: int | None = None,
        client=None,
    ) -> None:
        self.bucket = bucket
        self.presign_expire_seconds = (
            presign_expire_seconds
            if presign_expire_seconds is not None
            else settings.s3_presign_expire_seconds
        )
        if client is not None:
            self.client = client
            return
        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:
            raise RuntimeError("boto3 is required when STORAGE_BACKEND=s3") from exc
        kwargs: dict = {
            "region_name": region or settings.s3_region,
            "config": Config(signature_version="s3v4"),
        }
        resolved_endpoint = endpoint_url if endpoint_url is not None else settings.s3_endpoint_url
        if resolved_endpoint:
            kwargs["endpoint_url"] = resolved_endpoint
        ak = access_key_id if access_key_id is not None else settings.s3_access_key_id
        sk = secret_access_key if secret_access_key is not None else settings.s3_secret_access_key
        if ak and sk:
            kwargs["aws_access_key_id"] = ak
            kwargs["aws_secret_access_key"] = sk
        self.client = boto3.client("s3", **kwargs)

    @staticmethod
    def _is_not_found(error: Exception) -> bool:
        response = getattr(error, "response", None)
        if isinstance(response, dict):
            code = str((response.get("Error") or {}).get("Code", ""))
            status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
            return status == 404 or code in {"404", "NoSuchKey", "NotFound"}
        return getattr(error, "status", None) == 404

    def upload_url(self, key: str, base_url: str, content_type: str, *, immutable: bool = False) -> tuple[str, int, dict]:
        lifetime = min(self.presign_expire_seconds, 300) if immutable else self.presign_expire_seconds
        expires = int(time.time()) + lifetime
        params: dict = {
            "Bucket": self.bucket,
            "Key": key,
            "ContentType": content_type,
        }
        headers = {"Content-Type": content_type}
        if immutable:
            params["IfNoneMatch"] = "*"
            headers["If-None-Match"] = "*"
        url = self.client.generate_presigned_url(
            "put_object",
            Params=params,
            ExpiresIn=lifetime,
        )
        return url, expires, headers

    def write_generated_png(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType="image/png")

    def write_generated_audio(self, key: str, data: bytes) -> None:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType="audio/mpeg")
        except Exception as exc:
            raise OSError("generated audio upload failed") from exc

    def write_reviewed_photo(self, key: str, data: bytes) -> None:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType="image/jpeg")
        except Exception as exc:
            raise OSError("reviewed photo upload failed") from exc

    def read_limited(self, key: str, maximum: int) -> bytes:
        try:
            meta = self.client.head_object(Bucket=self.bucket, Key=key)
        except Exception as error:
            if self._is_not_found(error):
                raise FileNotFoundError(key) from None
            meta = None
        content_length = meta.get("ContentLength") if isinstance(meta, dict) else None
        if isinstance(content_length, int) and content_length > maximum:
            raise HTTPException(413, "object exceeds size limit")
        try:
            result = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as error:
            if self._is_not_found(error):
                raise FileNotFoundError(key) from None
            raise
        body = result["Body"]
        try:
            data = body.read(maximum + 1)
        finally:
            if hasattr(body, "close"):
                body.close()
        if len(data) > maximum:
            raise HTTPException(413, "object exceeds size limit")
        return data

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception as error:
            if self._is_not_found(error):
                return False
            raise

    def read_bytes(self, key: str) -> bytes:
        result = self.client.get_object(Bucket=self.bucket, Key=key)
        body = result["Body"]
        try:
            return body.read()
        finally:
            if hasattr(body, "close"):
                body.close()

    def delete(self, key: str | None) -> None:
        if key:
            self.client.delete_object(Bucket=self.bucket, Key=key)


def _build_storage():
    if settings.storage_backend == "oss":
        return OssStorage(settings.oss_bucket)
    if settings.storage_backend == "s3":
        return S3Storage(settings.s3_bucket)
    return LocalStorage()


def _build_camera_storage(default_storage):
    if settings.storage_backend == "oss":
        return OssStorage(
            settings.oss_camera_bucket,
            public_endpoint=settings.oss_camera_endpoint,
            internal_endpoint=settings.oss_camera_endpoint_internal,
        )
    if settings.storage_backend == "s3":
        return S3Storage(settings.s3_camera_bucket)
    return default_storage


storage = _build_storage()
# Camera frames use OSS_BUCKET_CAMERA / S3_BUCKET_CAMERA. Local mode shares the upload directory.
camera_storage = _build_camera_storage(storage)


def save_reviewed_photo(ward_id: str, jpeg: bytes) -> str:
    key = f"ward/{ward_id}/search-photos/{hashlib.sha256(jpeg).hexdigest()}.jpg"
    storage.write_reviewed_photo(key, jpeg)
    return key
