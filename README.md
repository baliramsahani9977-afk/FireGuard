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

Install the backend dependencies from `requirements.txt`, then start the FastAPI service with `uvicorn fireguard_api:app --host 0.0.0.0 --port 8000`. It validates the fire/smoke model's actual class names and the cigarette ONNX metadata at startup, then exposes all three classes from `/predict`. The frontend checks `/health` and sends still-image files and sampled camera frames to `/predict` as multipart field `file`. Configure `VITE_FIREGUARD_API_URL` to the reachable API origin; local development falls back to localhost when the variable is blank. Production builds need this value set to the deployed HTTPS API. If the API is offline, image and live-camera analysis fall back to the bundled ONNX models when available. Video analysis stays local. See [DEPLOYMENT.md](DEPLOYMENT.md) for Render and Vercel setup and required environment variables.

## AI Assistant

The authenticated `/assistant` page uses the FastAPI routes under `/api/assistant`. The API verifies each Supabase access token with Supabase Auth and scopes conversation, message, detection and investigation reads to the authenticated owner. Answers come from a deterministic Python intent engine, the current user's Supabase detection and investigation feed, and a built-in fire-safety guide. The assistant does not call an external language-model API or require a model key. Unsupported wording gets a useful in-app prompt instead of an API fallback. Replies label saved records separately from general safety guidance. Detection records are model signals, not confirmed incidents. Causes are reported only from investigation records with a verified cause.

Confirmed fire events from camera, image, and video analysis can send a formatted email through backend SMTP. Configure the SMTP environment on Render, apply `supabase/migrations/004_email_notifications.sql`, then open the authenticated **Notifications** page to review status/history or send a real test email. Repeated frames are deduplicated and limited by a configurable cooldown. See [DEPLOYMENT.md](DEPLOYMENT.md) for provider setup and troubleshooting.

Keep the browser's Supabase URL and publishable key in `.env.local` (the URL may be the project URL or its `/rest/v1/` endpoint). Copy `.env.backend.example` to `.env.backend` on the backend host and set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, and `SUPABASE_SERVICE_ROLE_KEY` there. The assistant needs no Gemini key or external model configuration. Never put the service-role key in a `VITE_*` variable or frontend deployment setting. Add the deployed frontend origin to `FIREGUARD_CORS_ORIGINS` and set the production `VITE_FIREGUARD_API_URL` to the deployed backend origin.

For a fresh Supabase project, run migrations `001_initial_schema.sql`, `002_assistant_and_detection_schema.sql`, `003_incident_investigations.sql`, and `004_email_notifications.sql` in order in the SQL Editor. These migrations create the profile signup trigger, conversation/message/usage records, detection records, verified investigation records, detection-to-investigation links, per-user notification history, ownership policies and required grants. Do not execute migrations automatically from the application.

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

