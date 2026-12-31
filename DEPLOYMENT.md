# FireGuard deployment configuration

## Render FastAPI service

Deploy this repository's `master` branch as a Render Blueprint using `render.yaml` (repository root). It creates the Python web service with a `PORT`-aware Uvicorn command and `/health` health check. The backend starts serving while the two detection models load; `/health` reports `starting`, `online`, or `degraded`, and prediction requests return HTTP 503 until both validated models are ready.

Set these values in the Render service environment. Do not put the secret values in Git:

| Variable | Value |
| --- | --- |
| `FIREGUARD_CORS_ORIGINS` | Set by the Blueprint to `https://fire-guard.vercel.app`. The API also allows this project's `fire-guard-*.vercel.app` deployment aliases. Add any custom domain's exact origin here. |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_PUBLISHABLE_KEY` | Supabase publishable/anon key used to verify user sessions |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service-role key; backend only |
| `GEMINI_API_KEY` | Gemini API key; backend only |
| `GEMINI_MODEL` | A Gemini model enabled for this key; currently defaults to `gemini-3.8-flash` to match `assistant_api.py` |
| `HF_TOKEN` | Optional Hugging Face token if the configured model repository later requires access. The current public model does not require one. |

The model defaults are `FIREGUARD_MODEL_REPO=rabahdev/fire-smoke-yolov8n`, `FIREGUARD_MODEL_FILENAME=best.pt`, and the repository's `public/models/cigarette_detector.onnx`. The service validates class names when loading: the downloaded model must include fire and smoke, and the checked-in ONNX model must identify its class as cigarette/smoking. Set `FIREGUARD_CIGARETTE_MODEL_PATH` only if the checked-in file is intentionally relocated. `HF_TOKEN` is passed to the Hugging Face downloader only when set. Model files are cached by the Hugging Face Hub for the lifetime of the service filesystem; they are not downloaded per request.

Run the Supabase migrations `supabase/migrations/001_initial_schema.sql` and `002_assistant_and_detection_schema.sql` if they have not already been applied. The assistant continues to verify each bearer token with Supabase Auth and scopes conversations, messages, and detection lookups by that authenticated user's ID. Browser detection history continues to sync with the existing user-scoped RLS policies.

Render's `1c-2g` compute plan is configured in the Blueprint because PyTorch and both detector runtimes need more memory than the 512 MB plan. This is a paid plan; check the current Render billing page before creating the service. A private Hugging Face repository additionally needs a valid `HF_TOKEN`.

## Vercel frontend

Set this build-time Production environment variable in the existing Vercel project:

| Variable | Value |
| --- | --- |
| `VITE_FIREGUARD_API_URL` | Public HTTPS origin of the Render service, for example `https://fireguard-api.onrender.com` (no `/health` or `/predict` suffix) |

Redeploy the Vercel frontend after changing this variable because Vite embeds it at build time. Keep the existing `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` configuration as-is. Never set `SUPABASE_SERVICE_ROLE_KEY`, `GEMINI_API_KEY`, or `HF_TOKEN` as Vercel variables; they belong only on Render. Local development still falls back to `http://127.0.0.1:8000` when `VITE_FIREGUARD_API_URL` is unset.

## Endpoints and model behavior

- `GET /health`: backend/model readiness and non-secret model load status.
- `POST /predict`: JPEG, PNG, or WebP multipart field `file`, maximum 20 MiB. Returns normalized source-image pixel boxes and the validated class labels `fire`, `smoke`, and `smoking` (when detected).
- `/api/assistant/*`: existing authenticated Gemini and Supabase routes.

The frontend keeps the bundled Firewatch fire/smoke ONNX and cigarette ONNX inference fallback. The remote backend and local fallback both return the three hazard types. No synthetic detections or assistant answers are used.
