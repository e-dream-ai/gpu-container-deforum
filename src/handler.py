from __future__ import annotations

import json
import os
import tempfile
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import boto3
import requests
import runpod
from botocore.config import Config
from runpod.serverless.utils.rp_validator import validate

from predict import Predictor, ProgressCallback
from rp_schema import INPUT_SCHEMA


REFRESH_WORKER = os.environ.get("REFRESH_WORKER", "false").lower() == "true"
REMOTE_INPUT_KEYS = ("video_init_path", "video_mask_path")
DOWNLOAD_TIMEOUT_SECONDS = (10, 120)
DOWNLOAD_CHUNK_SIZE = 1024 * 1024
DEFAULT_UPLOAD_DIRECTORY = "test-renders"
DEFAULT_PRESIGNED_EXPIRY_SECONDS = 86400

Event = dict[str, Any]
Handler = Callable[[Event], dict[str, Any]]


@dataclass(frozen=True)
class R2Uploader:
    client: Any
    bucket: str
    upload_directory: str
    presigned_expiry_seconds: int

    @classmethod
    def from_env(cls) -> R2Uploader:
        client = boto3.client(
            "s3",
            endpoint_url=os.environ["R2_ENDPOINT_URL"],
            aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
            region_name="auto",
            config=Config(s3={"addressing_style": "path"}),
        )
        return cls(
            client=client,
            bucket=os.environ["R2_BUCKET_NAME"],
            upload_directory=os.environ.get(
                "R2_UPLOAD_DIRECTORY", DEFAULT_UPLOAD_DIRECTORY
            ),
            presigned_expiry_seconds=int(
                os.environ.get("R2_PRESIGNED_EXPIRY", DEFAULT_PRESIGNED_EXPIRY_SECONDS)
            ),
        )

    def upload(self, video_path: Path) -> dict[str, Any]:
        key = f"{self.upload_directory}/{uuid.uuid4()}.mp4"
        self.client.upload_file(str(video_path), self.bucket, key)
        url = self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=self.presigned_expiry_seconds,
        )
        return {
            "video": url,
            "s3_key": key,
            "bucket": self.bucket,
            "expires_in": self.presigned_expiry_seconds,
        }


def download_remote_input(url: str, directory: Path) -> Path:
    target = directory / f"{uuid.uuid4().hex}{Path(urlparse(url).path).suffix}"
    with requests.get(url, stream=True, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
        response.raise_for_status()
        with target.open("wb") as handle:
            for chunk in response.iter_content(DOWNLOAD_CHUNK_SIZE):
                handle.write(chunk)
    return target


def localize_remote_inputs(settings: dict[str, Any], directory: Path) -> None:
    for key in REMOTE_INPUT_KEYS:
        value = settings.get(key)
        if not isinstance(value, str) or not value.startswith(("http://", "https://")):
            continue
        try:
            settings[key] = str(download_remote_input(value, directory))
        except (requests.RequestException, OSError) as error:
            print(f"[Run][Warning] Could not download {key}, using the URL: {error}")


def progress_reporter(event: Event) -> ProgressCallback:
    started = time.perf_counter()

    def report(percent: float, preview: str | None = None) -> None:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        countdown_ms = (
            int((elapsed_ms / percent) * (100 - percent)) if percent > 0 else 0
        )
        update: dict[str, Any] = {
            "progress": round(float(percent), 1),
            "countdown_ms": countdown_ms,
        }
        if preview:
            update["preview_frame"] = preview
        runpod.serverless.progress_update(event, update)

    return report


def render(
    predictor: Predictor,
    uploader: R2Uploader,
    event: Event,
    settings: dict[str, Any],
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="deforum-job-") as workdir:
        job_dir = Path(workdir)
        localize_remote_inputs(settings, job_dir)
        settings_file = job_dir / "settings.json"
        settings_file.write_text(json.dumps(settings), encoding="utf-8")

        result = predictor.predict(settings_file, progress_reporter(event))
        try:
            return uploader.upload(result.video_path)
        finally:
            result.discard()


def make_handler(predictor: Predictor, uploader: R2Uploader) -> Handler:
    def handler(event: Event) -> dict[str, Any]:
        validated = validate(event.get("input") or {}, INPUT_SCHEMA)
        if validated.get("errors"):
            return {"error": f"Invalid input: {validated['errors']}"}
        settings: dict[str, Any] = validated["validated_input"]["settings"]

        try:
            output = render(predictor, uploader, event, settings)
        except Exception as error:
            traceback.print_exc()
            return {"error": f"{type(error).__name__}: {error}", "refresh_worker": True}
        return {**output, "refresh_worker": REFRESH_WORKER}

    return handler


def main() -> None:
    uploader = R2Uploader.from_env()
    predictor = Predictor()
    predictor.setup()
    runpod.serverless.start({"handler": make_handler(predictor, uploader)})


if __name__ == "__main__":
    main()
