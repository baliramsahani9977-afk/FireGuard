from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from ultralytics import YOLO
from huggingface_hub import hf_hub_download
import tempfile
import os

app = FastAPI(title="FireGuard AI Detection API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"]
)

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
