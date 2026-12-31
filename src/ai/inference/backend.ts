import type { Detection, Hazard } from '../../types';

export type BackendStatus = { state: 'checking' | 'online' | 'offline' | 'model-error'; message: string };

const configuredUrl = import.meta.env.VITE_FIREGUARD_API_URL?.trim()
  || (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '');
export const FIREGUARD_API_URL = configuredUrl.replace(/\/+$/, '');

let backendStatus: BackendStatus = { state: 'checking', message: 'Checking Python detection backend' };
const listeners = new Set<() => void>();
let healthTimer: number | undefined;
let healthCheckRunning = false;

function publish(status: BackendStatus) {
  backendStatus = status;
  for (const listener of listeners) listener();
}

export function subscribeBackendStatus(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getBackendStatus() { return backendStatus; }

export class BackendUnavailableError extends Error {
  constructor(message = 'Python detection backend is offline') {
    super(message);
    this.name = 'BackendUnavailableError';
  }
}

export function isBackendUnavailableError(error: unknown): error is BackendUnavailableError {
  return error instanceof BackendUnavailableError;
}

export async function fetchBackend(url: string, init: RequestInit = {}, timeoutMs = 15000): Promise<Response> {
  if (!FIREGUARD_API_URL) {
    throw new BackendUnavailableError('VITE_FIREGUARD_API_URL is not configured for this production deployment.');
  }
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (error) {
    if (error instanceof Error && (error.name === 'AbortError' || error instanceof TypeError)) {
      throw new BackendUnavailableError(`The FireGuard API at ${FIREGUARD_API_URL} did not respond. It may be waking up or unavailable; check the Render service and its allowed CORS origin.`);
    }
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
}

async function responseDetail(response: Response, fallback: string): Promise<string> {
  try {
    const payload = await response.json() as { detail?: unknown; error?: unknown };
    if (typeof payload.detail === 'string') return payload.detail;
    if (typeof payload.error === 'string') return payload.error;
  } catch {
    // Keep the HTTP status message when the server did not return JSON.
  }
  return fallback;
}

export async function checkBackend() {
  if (healthCheckRunning) return;
  healthCheckRunning = true;
  publish({ state: 'checking', message: 'Waiting for the Render backend; a sleeping service may take up to 90 seconds to wake' });
  try {
    // Render may take close to a minute to wake a sleeping instance. Keep the
    // UI in a checking state during that window instead of reporting offline.
    const response = await fetchBackend(`${FIREGUARD_API_URL}/health`, {}, 90000);
    if (!response.ok) throw new Error(`Backend health check returned HTTP ${response.status}.`);
    const health = await response.json() as { status?: unknown; model_loaded?: unknown; model_errors?: Record<string, unknown> };
    if (health.status === 'starting') {
      publish({ state: 'checking', message: 'Backend is online; detection models are loading' });
      return;
    }
    if (health.status !== 'online' || health.model_loaded !== true) {
      const failed = Object.keys(health.model_errors ?? {});
      publish({
        state: 'model-error',
        message: failed.length ? `Backend is reachable, but these models failed to load: ${failed.join(', ')}` : 'Backend is reachable, but its detection models are not ready',
      });
      return;
    }
    publish({ state: 'online', message: 'Python detection backend and all models are ready' });
  } catch (error) {
    if (isBackendUnavailableError(error)) publish({ state: 'offline', message: error.message });
    else publish({ state: 'model-error', message: error instanceof Error ? error.message : 'Backend health check failed' });
  } finally {
    healthCheckRunning = false;
  }
}

export function startBackendHealthChecks() {
  if (typeof window === 'undefined' || healthTimer !== undefined) return;
  void checkBackend();
  healthTimer = window.setInterval(() => void checkBackend(), 15000);
}

function hazardFromLabel(label: unknown): Hazard | null {
  if (typeof label !== 'string') return null;
  const normalized = label.trim().toLowerCase().replace(/[_-]/g, ' ');
  if (normalized === 'fire' || normalized === 'flame') return 'fire';
  if (normalized === 'smoke') return 'smoke';
  if (normalized.includes('cigarette') || normalized === 'smoking' || normalized === 'smoker') return 'smoking';
  return null;
}

type PredictResponse = {
  success?: boolean;
  error?: string;
  detail?: string;
  detections?: Array<{ class?: unknown; confidence?: unknown; box?: unknown }>;
  image_width?: unknown;
  image_height?: unknown;
};

export async function predictImage(file: Blob, filename = 'image.jpg'): Promise<Detection[]> {
  const form = new FormData();
  form.append('file', file, filename);
  let response: Response;
  try {
    response = await fetchBackend(`${FIREGUARD_API_URL}/predict`, { method: 'POST', body: form }, 45000);
  } catch (error) {
    if (isBackendUnavailableError(error)) publish({ state: 'offline', message: error.message });
    throw error;
  }
  if (!response.ok) {
    const detail = await responseDetail(response, `Prediction request failed (HTTP ${response.status}).`);
    if (response.status >= 500) publish({ state: 'model-error', message: detail });
    throw new Error(detail);
  }
  let payload: PredictResponse;
  try {
    payload = await response.json() as PredictResponse;
  } catch {
    throw new Error('Prediction backend returned invalid JSON.');
  }
  if (payload.success === false || payload.error || payload.detail) {
    throw new Error(payload.detail || payload.error || 'Prediction backend could not analyze this image.');
  }
  if (!Array.isArray(payload.detections)) throw new Error('Prediction backend response is missing its detections list.');
  const imageWidth = Number(payload.image_width);
  const imageHeight = Number(payload.image_height);
  if (!Number.isFinite(imageWidth) || imageWidth <= 0 || !Number.isFinite(imageHeight) || imageHeight <= 0) {
    throw new Error('Prediction backend returned invalid image dimensions.');
  }
  const timestamp = new Date().toISOString();
  return payload.detections.flatMap((item): Detection[] => {
    const type = hazardFromLabel(item.class);
    const confidence = Number(item.confidence);
    const box = item.box;
    if (!type || !Number.isFinite(confidence) || !Array.isArray(box) || box.length !== 4) return [];
    const [rawX1, rawY1, rawX2, rawY2] = box.map(Number);
    if (![rawX1, rawY1, rawX2, rawY2].every(Number.isFinite) || rawX2 <= rawX1 || rawY2 <= rawY1) return [];
    const x1 = Math.max(0, Math.min(1, rawX1 / imageWidth));
    const y1 = Math.max(0, Math.min(1, rawY1 / imageHeight));
    const x2 = Math.max(0, Math.min(1, rawX2 / imageWidth));
    const y2 = Math.max(0, Math.min(1, rawY2 / imageHeight));
    if (x2 <= x1 || y2 <= y1) return [];
    return [{ type, confidence: Math.max(0, Math.min(1, confidence)), x: x1, y: y1, width: x2 - x1, height: y2 - y1, timestamp }];
  });
}

startBackendHealthChecks();
