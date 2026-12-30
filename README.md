# FIREGUARD AI

FIREGUARD AI is an educational browser prototype for fire and smoke visual detection. It is **not** a certified fire alarm or a replacement for approved fire safety equipment. It does not connect to alarm hardware.

## Start

```sh
npm install
npm run dev
```

Production build: `npm run build`. Preview: `npm run preview`.

## Built-in model

The app bundles `leskoont/firewatch` YOLO11s ONNX release v0.1.0 at `public/models/firewatch-yolo11s.onnx`. It loads automatically in the browser; users do not need to locate or choose a model file. The 37.9 MB file is verified against SHA-256 `1ab25ae6a26e711542e5b5e9670611476719532bc00ef1bd1a1657c01f24c2b4` before use.

Verified model contract:

- Classes: `0 = smoke`, `1 = fire`.
- Input: static float32 `[1,3,640,640]`, RGB channels, values normalized to `[0,1]`.
- Preprocessing: aspect-preserving 640×640 letterbox, padding color RGB 114, bilinear resize.
- Output: raw YOLO head `[1,6,8400]`: 4 box channels plus 2 sigmoid class scores; no NMS is embedded in the graph.
- Postprocessing: class thresholds of 0.50 for smoke and 0.40 for fire (publisher's documented defaults), class-aware greedy NMS at IoU 0.45, box unpadding and scale back to source dimensions.
- Runtime: ONNX Runtime Web, WebAssembly provider. The bundled model remains available for local fallback and video analysis. Still images and sampled live-camera frames use the Python API when it is online.

The model is published by Max Nikonov in the [Firewatch repository](https://github.com/leskoont/firewatch), licensed AGPL-3.0 (including its weights and code using them per the publisher). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSE-AGPL-3.0.txt](LICENSE-AGPL-3.0.txt). D-Fire is identified by the model publisher as CC0 1.0; its source notes that some third-party public images retain original restrictions. This project does not bundle the image dataset.

## Python detection backend

Start the existing FastAPI service with `python fireguard_api.py` in the project environment. The frontend checks `/health` and sends still-image files and sampled camera frames to `/predict` as multipart field `file`. Configure the API origin with `VITE_FIREGUARD_API_URL`; `.env.example` shows the localhost development default. Restart Vite after changing the environment variable. If the API is offline, image and live-camera analysis fall back to the bundled ONNX model when available. Video analysis stays local.

## Evaluation evidence and limits

The publisher's D-Fire test report gives mAP50 0.731 overall, 0.646 for fire, and 0.816 for smoke on a 1,962-image deduplicated test subset. This is a report from the model publisher, not an independent evaluation of FIREGUARD's browser integration. The same report notes duplicates inflate full-test metrics, fire detection is weaker for small objects, and smoke can be confused with fog, steam, or dust. A detection score is the model output, not a probability guarantee or proof of a hazard.

This integration was run with the shipped ONNX Runtime Web WASM backend on three labeled D-Fire test examples: normal (no annotations), smoke-only, and fire-only, plus a mixed fire-and-smoke example. Spot-check images and model outputs are documented in [MODEL_EVALUATION_NOTES.md](MODEL_EVALUATION_NOTES.md). These spot checks verify the inference path; they do not replace a broad independent benchmark.

## Features

- Still-image uploads and sampled live-camera frames use the Python API when available, with local ONNX fallback. Sampled video analysis remains local.
- Model loading runs automatically, verifies a checksum, validates the ONNX input/output metadata, and reports load errors rather than inventing results.
- Event history and alerts are stored in browser localStorage.
- No face recognition, identity records, or alarm hardware integrations. Image and live-camera frames are sent to the configured API (localhost by default).

The model may miss hazards or produce false detections. Never treat a no-detection result as proof that an area is safe. Keep certified detection equipment active.

## Dataset and model development

Dataset intake, license review, training guidance, live-camera design, the current model card and evaluation status are documented in [DATASET_SOURCES.md](DATASET_SOURCES.md), [DATASET_LICENSES.md](DATASET_LICENSES.md), [TRAINING_GUIDE.md](TRAINING_GUIDE.md), [LIVE_CAMERA_ARCHITECTURE.md](LIVE_CAMERA_ARCHITECTURE.md), [MODEL_CARD.md](MODEL_CARD.md) and [EVALUATION_REPORT.md](EVALUATION_REPORT.md). No training dataset was downloaded and no replacement model was trained in the current workspace.

