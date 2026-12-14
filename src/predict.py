from __future__ import annotations

import base64
import json
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np
from PIL import Image

from deforum import DeforumAnimationPipeline
from deforum.utils.constants import config as deforum_config


MODEL_FILENAME = "protovisionXLHighFidelity3D_releaseV660Bakedvae.safetensors"
DEFAULT_PREVIEW_MAX_SIDE = 512
DEFAULT_PREVIEW_JPEG_QUALITY = 85
DEFAULT_MAX_FRAMES = 100

FrameCallback = Callable[[dict[str, Any]], None]


class ProgressCallback(Protocol):
    def __call__(self, percent: float, preview: str | None = None) -> None: ...


@dataclass(frozen=True)
class RenderResult:
    video_path: Path
    frames_dir: Path | None

    def discard(self) -> None:
        self.video_path.unlink(missing_ok=True)
        if self.frames_dir is not None:
            shutil.rmtree(self.frames_dir, ignore_errors=True)


def checkpoint_path() -> Path:
    path = Path(deforum_config.model_dir) / MODEL_FILENAME
    if not path.is_file():
        raise FileNotFoundError(f"Checkpoint missing from the image: {path}")
    return path


def encode_preview(image: object, max_side: int, jpeg_quality: int) -> str | None:
    if isinstance(image, Image.Image):
        thumbnail = image.copy()
        thumbnail.thumbnail((max_side, max_side))
        buffer = BytesIO()
        thumbnail.convert("RGB").save(buffer, format="JPEG", quality=jpeg_quality)
        return base64.b64encode(buffer.getvalue()).decode("utf-8")

    if not isinstance(image, np.ndarray):
        return None

    height, width = image.shape[:2]
    if height == 0 or width == 0:
        return None

    scale = max_side / max(height, width)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    preview = cv2.resize(image, size, interpolation=interpolation)
    if preview.ndim == 3 and preview.shape[2] == 3 and preview.dtype == np.uint8:
        preview = cv2.cvtColor(preview, cv2.COLOR_RGB2BGR)

    encoded, jpeg = cv2.imencode(
        ".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality]
    )
    if not encoded:
        return None
    return base64.b64encode(jpeg.tobytes()).decode("utf-8")


def safe_preview(image: object, max_side: int, jpeg_quality: int) -> str | None:
    try:
        return encode_preview(image, max_side, jpeg_quality)
    except Exception as error:
        print(f"[Run][Warning] Preview generation failed: {error}")
        return None


def frame_callback(
    params: dict[str, Any], progress_callback: ProgressCallback
) -> FrameCallback:
    max_side = int(params.get("preview_max_side", DEFAULT_PREVIEW_MAX_SIDE))
    jpeg_quality = int(params.get("preview_jpeg_quality", DEFAULT_PREVIEW_JPEG_QUALITY))
    max_frames = params.get("max_frames", DEFAULT_MAX_FRAMES)

    def on_frame(data: dict[str, Any]) -> None:
        frame_idx = data.get("frame_idx")
        if frame_idx is None:
            return
        image = data.get("image")
        if image is None:
            image = data.get("img")
        percent = round((frame_idx / max_frames) * 100, 1)
        preview = None if image is None else safe_preview(image, max_side, jpeg_quality)
        progress_callback(percent, preview)

    return on_frame


def prompts_by_keyframe(params: dict[str, Any]) -> object:
    prompts = params.get("prompts", {})
    if not isinstance(prompts, str):
        return prompts
    lines = [line for line in prompts.splitlines() if line.strip()]
    keyframes = [
        key for key in str(params.get("keyframes", "0")).splitlines() if key.strip()
    ]
    return dict(zip(keyframes, lines, strict=False))


def frames_dir_of(animation: object) -> Path | None:
    outdir = getattr(animation, "outdir", None)
    if not outdir:
        return None
    frames_dir = Path(outdir).resolve()
    if Path(deforum_config.output_dir).resolve() not in frames_dir.parents:
        return None
    return frames_dir


class Predictor:
    def __init__(self) -> None:
        self.pipe: Any = None

    def setup(self) -> None:
        checkpoint = checkpoint_path()
        print(f"[Init] Using checkpoint {checkpoint}")
        pipeline = DeforumAnimationPipeline.from_file(model_path=str(checkpoint))
        pipeline.keep_models_loaded = True

        started = time.perf_counter()
        pipeline.generator.load_model()
        print(f"[Init] Checkpoint ready in {time.perf_counter() - started:.1f}s")
        self.pipe = pipeline

    def predict(
        self,
        settings_file: Path,
        progress_callback: ProgressCallback,
    ) -> RenderResult:
        if self.pipe is None:
            raise RuntimeError("Predictor.setup() must run before predict()")

        params: dict[str, Any] = json.loads(settings_file.read_text(encoding="utf-8"))
        params["settings_file"] = str(settings_file)
        params["animation_prompts"] = prompts_by_keyframe(params)
        params["timestring"] = (
            params.get("resume_from_timestring") and params.get("resume_timestring")
        ) or time.strftime("%Y%m%d%H%M%S")
        self.pipe.generator.optimize = params.get("optimize", True)

        print(f"[Run] Starting pipeline with timestring={params['timestring']}")
        animation = self.pipe(
            callback=frame_callback(params, progress_callback), **params
        )

        video_path = getattr(animation, "video_path", None)
        if not video_path:
            raise RuntimeError("Deforum finished without producing a video")
        print(f"[Run] Pipeline finished, video_path={video_path}")
        return RenderResult(
            video_path=Path(video_path), frames_dir=frames_dir_of(animation)
        )
