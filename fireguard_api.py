from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from ultralytics import YOLO
from huggingface_hub import hf_hub_download
import tempfile
import os

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env.local"))
load_dotenv(os.path.join(os.path.dirname(__file__), ".env.backend"))

from assistant_api import router as assistant_router

app = FastAPI(title="FireGuard AI Detection API")

configured_origins = os.getenv("FIREGUARD_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
allowed_origins = [origin.strip() for origin in configured_origins.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(assistant_router)

print("Loading FireGuard YOLO model...")
MODEL_PATH = hf_hub_download(
    repo_id="rabahdev/fire-smoke-yolov8n",
    filename="best.pt"
)
model = YOLO(MODEL_PATH)
print("MODEL READY:", model.names)

@app.get("/health")
def health():
    return {
        "status": "online",
        "model_loaded": True,
        "classes": model.names
    }

@app.post("/predict")
async def predict(file: UploadFile = File(...)):
    suffix = os.path.splitext(file.filename or "image.jpg")[1] or ".jpg"
    path = None

    try:
        content = await file.read()
        if not content:
            return {"error": "Empty image uploaded"}

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp:
            temp.write(content)
            path = temp.name

        results = model.predict(source=path, conf=0.25, verbose=False)

        detections = []
        for result in results:
            for box in result.boxes:
                detections.append({
                    "class": model.names[int(box.cls[0])],
                    "confidence": round(float(box.conf[0]), 4),
                    "box": [round(float(v), 2) for v in box.xyxy[0].tolist()]
                })

        return {
            "success": True,
            "detections": detections,
            "count": len(detections),
            "image_width": results[0].orig_shape[1],
            "image_height": results[0].orig_shape[0]
        }

    except Exception as e:
        return {"success": False, "error": str(e)}

    finally:
        if path and os.path.exists(path):
            os.remove(path)
