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
| `SMTP_HOST` | SMTP host supplied by your email provider |
| `SMTP_PORT` | `587` for STARTTLS or `465` for implicit TLS |
| `SMTP_USERNAME` | SMTP account username; leave blank only if the provider does not require authentication |
| `SMTP_PASSWORD` | SMTP password or provider app password; Render secret only |
| `SMTP_FROM_EMAIL` | Sender address authorized by the SMTP provider, e.g. `FireGuard <alerts@your-domain.example>` |
| `FIRE_ALERT_EMAIL` | Configured destination address for real detection and test emails |
| `FIRE_ALERT_COOLDOWN_SECONDS` | Optional duplicate suppression window (default `300`, range `0`–`86400`) |
| `FIRE_ALERT_INCIDENT_RESET_SECONDS` | Optional quiet period required before a new fire incident can alert (default `120`, range `0`–`86400`) |
| `HF_TOKEN` | Optional Hugging Face token if the configured model repository later requires access. The current public model does not require one. |

The model defaults are `FIREGUARD_MODEL_REPO=rabahdev/fire-smoke-yolov8n`, `FIREGUARD_MODEL_FILENAME=best.pt`, and the repository's `public/models/cigarette_detector.onnx`. The service validates class names when loading: the downloaded model must include fire and smoke, and the checked-in ONNX model must identify its class as cigarette/smoking. Set `FIREGUARD_CIGARETTE_MODEL_PATH` only if the checked-in file is intentionally relocated. `HF_TOKEN` is passed to the Hugging Face downloader only when set. Model files are cached by the Hugging Face Hub for the lifetime of the service filesystem; they are not downloaded per request.

Apply Supabase migrations `001_initial_schema.sql`, `002_assistant_and_detection_schema.sql`, `003_incident_investigations.sql`, and `004_email_notifications.sql` in order if they have not already been applied. Do not run migrations automatically from the app. The assistant verifies each bearer token with Supabase Auth and scopes conversations, messages, detections, investigations, and notification history by that user's ID. Answers use the signed-in user's current detection and investigation rows plus FireGuard's built-in safety guide.

Configure SMTP variables in Render only. For port `587`, the backend uses STARTTLS; for port `465`, it uses TLS from connect. Use a provider app password when required, and authorize `SMTP_FROM_EMAIL` with that provider. The service logs a clear missing-configuration warning at startup but keeps detection and assistant endpoints available. Status masks the configured recipient. A real test email is sent from the authenticated Notifications page; requests are limited to one per minute and five per hour per account.

After a confirmed fire event from live camera, uploaded image, or sampled video is saved to that authenticated user's `detection_events`, the frontend sends the event ID to the protected backend. The backend confirms ownership and fire class before sending. Smoke-only and cigarette events are ignored. A database uniqueness constraint blocks duplicate sends for one event. Repeated fire events during an active incident are suppressed until the scene has been quiet for `FIRE_ALERT_INCIDENT_RESET_SECONDS`; a new incident must also pass `FIRE_ALERT_COOLDOWN_SECONDS`. SMTP runs outside the API event loop, and failures are recorded and surfaced in the UI without stopping inference. Notification history stores only a masked recipient. `FIREGUARD_TIMEZONE` remains an optional IANA timezone fallback (defaults to `Asia/Kolkata`); chat requests normally send the browser's timezone.

Render's `1c-2g` compute plan is configured in the Blueprint because PyTorch and both detector runtimes need more memory than the 512 MB plan. This is a paid plan; check the current Render billing page before creating the service. A private Hugging Face repository additionally needs a valid `HF_TOKEN`.

## Vercel frontend

Set this build-time Production environment variable in the existing Vercel project:

| Variable | Value |
| --- | --- |
| `VITE_FIREGUARD_API_URL` | Public HTTPS origin of the Render service, for example `https://fireguard-api.onrender.com` (no `/health` or `/predict` suffix) |

Redeploy the Vercel frontend after changing this variable because Vite embeds it at build time. Keep the existing `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` configuration as-is. Never set `SUPABASE_SERVICE_ROLE_KEY`, any `SMTP_*` value, `FIRE_ALERT_EMAIL`, or `HF_TOKEN` as Vercel variables; they belong only on Render. Local development still falls back to `http://127.0.0.1:8000` when `VITE_FIREGUARD_API_URL` is unset.

## Endpoints and model behavior

- `GET /health`: backend/model readiness and non-secret model load status.
- `POST /predict`: JPEG, PNG, or WebP multipart field `file`, maximum 20 MiB. Returns normalized source-image pixel boxes and the validated class labels `fire`, `smoke`, and `smoking` (when detected).
- `/api/assistant/*`: authenticated Supabase conversations with local FireGuard data and safety-guide responses.
- `GET /api/notifications/status`: authenticated SMTP setup and latest delivery status, with recipient masked.
- `POST /api/notifications/test`: authenticated genuine SMTP test email; limited to five per hour and one per minute per user.
- `GET /api/notifications/history`: authenticated per-user delivery history.
- `POST /api/notifications/fire`: authenticated fire-event delivery; verifies event ownership before sending.

The frontend keeps the bundled Firewatch fire/smoke ONNX and cigarette ONNX inference fallback. The remote backend and local fallback both return the three hazard types. No synthetic detections or assistant answers are used.

## SMTP setup and troubleshooting

1. In Render, set the SMTP variables and `FIRE_ALERT_EMAIL`; keep passwords out of Git and Vercel. Use port `587` or `465` as specified by your provider.
2. Apply `supabase/migrations/004_email_notifications.sql` in the Supabase SQL editor.
3. Restart/deploy the Render service, sign in to FireGuard, and open **Notifications**.
4. Confirm SMTP status and the masked recipient, then press **SEND TEST EMAIL**. A success response means SMTP accepted the message; check the inbox and spam folder for delivery.
5. Confirmed fire events from camera, image, and video detection use the same recipient. Repeated frames are deduplicated and limited by the cooldown.

If status reports missing settings, compare Render variable names exactly and restart the service. SMTP authentication errors usually mean the credentials or app password are wrong. Connection errors usually mean host, port, or provider access is wrong. A sender rejection means `SMTP_FROM_EMAIL` is not authorized. If history is unavailable, apply migration `004_email_notifications.sql`. Credentials and the full recipient are never returned by the API.
