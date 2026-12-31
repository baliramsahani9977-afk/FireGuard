"""FireGuard detection and authenticated assistant API.

Model loading happens once during application startup. A model download error is
reported by health checks and prediction requests without taking assistant or
health routes down.
"""

from __future__ import annotations

import asyncio
import importlib.util
from io import BytesIO
import logging
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from huggingface_hub import hf_hub_download
from PIL import Image, UnidentifiedImageError
from ultralytics import YOLO

logger = logging.getLogger("fireguard.api")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env.local")
load_dotenv(ROOT / ".env.backend")

from assistant_api import router as assistant_router  # noqa: E402
from fireguard_notifications import notification_config_status  # noqa: E402
from notifications_api import router as notifications_router  # noqa: E402

MAX_IMAGE_BYTES = 20 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
FIRE_SMOKE_REPO = os.getenv("FIREGUARD_MODEL_REPO", "rabahdev/fire-smoke-yolov8n")
FIRE_SMOKE_FILENAME = os.getenv("FIREGUARD_MODEL_FILENAME", "best.pt")
CIGARETTE_MODEL_PATH = Path(
    os.getenv("FIREGUARD_CIGARETTE_MODEL_PATH", str(ROOT / "public" / "models" / "cigarette_detector.onnx"))
)
HF_TOKEN = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_HUB_TOKEN") or None

models: dict[str, YOLO | None] = {"fire_smoke": None, "cigarette": None}
model_errors: dict[str, str | None] = {"fire_smoke": None, "cigarette": None}
inference_lock = asyncio.Lock()
model_load_complete = False


def _class_names(model: YOLO) -> dict[int, str]:
    names: Any = model.names
    if isinstance(names, list):
        return {index: str(name) for index, name in enumerate(names)}
    if isinstance(names, dict):
        return {int(index): str(name) for index, name in names.items()}
    raise ValueError("Model metadata does not contain a supported class-name map.")


def _normalise_label(label: str) -> str:
    value = label.strip().lower().replace("_", " ").replace("-", " ")
    if value in {"fire", "flame"}:
        return "fire"
    if value in {"smoke", "smoking smoke"}:
        return "smoke"
    if "cigarette" in value or value in {"smoking", "smoker"}:
        return "smoking"
    return ""


def _load_models() -> None:
    """Load and validate model labels once, outside request handling."""
    global model_load_complete
    try:
        fire_smoke_path = hf_hub_download(
            repo_id=FIRE_SMOKE_REPO,
            filename=FIRE_SMOKE_FILENAME,
            token=HF_TOKEN,
        )
        fire_smoke = YOLO(fire_smoke_path)
        mapped = {_normalise_label(name) for name in _class_names(fire_smoke).values()}
        if not {"fire", "smoke"}.issubset(mapped):
            raise ValueError("Configured fire/smoke model metadata must contain both fire and smoke classes.")
        models["fire_smoke"] = fire_smoke
        logger.info("Loaded fire/smoke model %s with validated labels %s", FIRE_SMOKE_REPO, _class_names(fire_smoke))
    except Exception as exc:  # Keep the API and assistant available if model hosting is unavailable.
        model_errors["fire_smoke"] = type(exc).__name__
        logger.exception("Could not load the configured fire/smoke model")

    try:
        cigarette_path = CIGARETTE_MODEL_PATH
        if cigarette_path.suffix.lower() == ".onnx" and importlib.util.find_spec("onnxruntime") is None:
            torch_fallback = cigarette_path.with_suffix(".pt")
            if torch_fallback.is_file():
                logger.warning(
                    "ONNX Runtime is unavailable; using the paired cigarette PyTorch model %s",
                    torch_fallback.name,
                )
                cigarette_path = torch_fallback
        if not cigarette_path.is_file():
            raise FileNotFoundError(f"Cigarette model file not found: {cigarette_path}")
        cigarette = YOLO(str(cigarette_path), task="detect")
        names = _class_names(cigarette)
        if not names or any(_normalise_label(name) != "smoking" for name in names.values()):
            raise ValueError("Cigarette model metadata must identify its class as cigarette or smoking.")
        models["cigarette"] = cigarette
        logger.info("Loaded cigarette model with validated labels %s", names)
    except Exception as exc:
        model_errors["cigarette"] = type(exc).__name__
        logger.exception("Could not load the configured cigarette model")
    finally:
        model_load_complete = True


@asynccontextmanager
async def lifespan(_: FastAPI):
    load_task: asyncio.Task[None] | None = None
    email_status = notification_config_status()
    if email_status["configured"]:
        logger.info("SMTP email notifications are configured (cooldown %s seconds)", email_status["cooldown_seconds"])
    else:
        logger.warning("SMTP email notifications are unavailable: %s", email_status["message"])
    if sys.platform == "win32":
        # This Windows/PyTorch build can access-violate in worker threads during
        # both torch.load and model.predict. Keep all model calls on the main
        # thread on Windows; Render (Linux) keeps the non-blocking path.
        logger.info("Running detection model operations on the main thread for Windows compatibility")
        _load_models()
    else:
        load_task = asyncio.create_task(asyncio.to_thread(_load_models))
    try:
        yield
    finally:
        if load_task is not None and load_task.done():
            await load_task
        models["fire_smoke"] = None
        models["cigarette"] = None


app = FastAPI(title="FireGuard AI Detection API", lifespan=lifespan)

raw_origins = os.getenv(
    "FIREGUARD_CORS_ORIGINS",
    "https://fire-guard.vercel.app,http://localhost:5173,http://127.0.0.1:5173",
)
allowed_origins = [origin.strip().rstrip("/") for origin in raw_origins.split(",") if origin.strip()]
if not allowed_origins or "*" in allowed_origins:
    raise RuntimeError("FIREGUARD_CORS_ORIGINS must contain explicit frontend origins; wildcard origins are not allowed.")
allowed_origins.append("https://fire-guardz-ai.vercel.app")

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    # Vercel assigns project deployments aliases such as
    # fire-guard-git-master-<team>.vercel.app. Keep this restricted to this
    # project's hostname prefix; do not use a wildcard origin.
    allow_origin_regex=r"https://fire-guard(?:-[a-z0-9-]+)?\.vercel\.app",
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    allow_credentials=False,
)
app.include_router(assistant_router)
app.include_router(notifications_router)


@app.get("/health")
async def health():
    loaded = {name: model is not None for name, model in models.items()}
    ready = all(loaded.values())
    return {
        "status": "online" if ready else "starting" if not model_load_complete else "degraded",
        "model_loaded": ready,
        "models": loaded,
        "model_errors": {name: error for name, error in model_errors.items() if error},
        "classes": {"fire_smoke": ["fire", "smoke"], "cigarette": ["smoking"]},
    }


def _run_prediction(path: str) -> tuple[list[dict[str, Any]], int, int]:
    fire_smoke = models["fire_smoke"]
    cigarette = models["cigarette"]
    if fire_smoke is None or cigarette is None:
        raise RuntimeError("All detection models are not ready.")

    with Image.open(path) as image:
        width, height = image.size

    detections: list[dict[str, Any]] = []
    for model, threshold in ((fire_smoke, 0.25), (cigarette, 0.25)):
        results = model.predict(source=path, conf=threshold, verbose=False)
        for result in results:
            names = _class_names(model)
            for box in result.boxes:
                class_id = int(box.cls[0])
                label = names.get(class_id, "")
                category = _normalise_label(label)
                if not category:
                    continue
                coordinates = [round(float(value), 2) for value in box.xyxy[0].tolist()]
                detections.append({
                    "class": category,
                    "confidence": round(float(box.conf[0]), 4),
                    "box": coordinates,
                })
    return detections, width, height


@app.post("/predict")
async def predict(file: UploadFile = File(...)):
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=415, detail="Upload a JPEG, PNG, or WebP image.")
    if models["fire_smoke"] is None or models["cigarette"] is None:
        raise HTTPException(status_code=503, detail="Detection models are not ready. Check GET /health for model status.")

    content = await file.read(MAX_IMAGE_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded image is empty.")
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds the 20 MB upload limit.")

    try:
        with Image.open(BytesIO(content)) as image:
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid supported image.") from exc

    suffix = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[file.content_type]
    temp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", suffix=suffix, delete=False) as temporary:
            temporary.write(content)
            temp_path = temporary.name
        async with inference_lock:
            if sys.platform == "win32":
                detections, width, height = _run_prediction(temp_path)
            else:
                detections, width, height = await asyncio.to_thread(_run_prediction, temp_path)
        return {
            "success": True,
            "detections": detections,
            "count": len(detections),
            "image_width": width,
            "image_height": height,
            "models": ["fire_smoke", "cigarette"],
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Image prediction failed")
        raise HTTPException(status_code=500, detail="Image analysis failed. Check backend logs for the model error.") from exc
    finally:
        await file.close()
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                logger.warning("Temporary image cleanup failed")
