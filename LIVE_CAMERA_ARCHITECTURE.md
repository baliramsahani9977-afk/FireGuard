# Live camera architecture

## Current path

`src/pages/LivePage.tsx` owns the camera stream, permission/error state, frame scheduler, temporal confirmation, metrics and overlays. It passes the live `<video>` element directly to the shared `detect()` function in `src/ai/inference/onnx.ts`; image, uploaded-video and webcam inputs therefore share the same 640×640 RGB letterbox, `[0,1]` normalization, ONNX tensor, class decode and class-aware NMS.

The current bundled Firewatch YOLO11s model declares float32 RGB NCHW `[1,3,640,640]`, raw output `[1,6,8400]`, and source classes `0=smoke`, `1=fire`. `createSession()` validates ONNX metadata before the session is accepted. The browser uses ONNX Runtime Web's WASM-only entry point because that is the execution path verified in this project. WebGPU is not enabled: this host does not expose a verified WebGPU-capable inference runtime, so a fast but untested provider path would be misleading. Unsupported WASM/runtime errors are shown as model/inference errors.

## Capture and scheduling

- `getUserMedia()` requests camera video only, with 1280×720 and 30 FPS as ideals; the browser may return a lower supported mode.
- Camera state and AI state are shown separately. Permission, device-not-found, busy-camera and inference errors have distinct messages.
- The page waits for `HAVE_CURRENT_DATA` and nonzero `videoWidth`/`videoHeight` before inference.
- `requestAnimationFrame` checks decoded-frame readiness and enforces a user-selectable minimum interval (250, 500 or 1,000 ms). Inference is awaited before another frame is scheduled, and a cross-effect `inFlight` ref prevents overlapping calls when paused/resumed.
- Hiding the tab pauses inference scheduling; returning to the tab resumes it. The camera stream stays active until Stop/Restart or unmount, and the page indicates hidden-tab pause when visible again.
- Stopping cancels the scheduler, stops every media track, clears `srcObject`, overlay and temporal history. Restart first replaces the prior stream.
- No dummy predictions are used for model warm-up. The first real frame uses the loaded session and its cold latency is included in the displayed inference measurement.

## Coordinates and outputs

The inference adapter letterboxes the full decoded camera frame. Overlay geometry measures the actual displayed `object-fit: contain` video area and places boxes inside that area, so black bars do not shift the boxes. Confidence values come from the ONNX output. Two-of-three recurrence with IoU matching is a display/alert confirmation rule, not additional model confidence. A detection can disappear when it is not present in the current model output.

## Metrics and limits

- Processed FPS is calculated from successful inference timestamps over a rolling window; latency is measured around `detect()` in milliseconds.
- Browser-dropped frames come from `getVideoPlaybackQuality()` where the browser exposes it. This is the browser's media statistic, not an estimate of all camera frames intentionally skipped by the AI scheduler.
- JS-agent memory is shown only when `performance.measureUserAgentSpecificMemory()` is available and permitted by the browser. It is not GPU/model-only memory.
- WebAssembly inference measured about 0.95–1.02 seconds per sample in a previous headless Edge plumbing check. That is not an independent hardware benchmark; live throughput varies by device and includes WASM CPU limits.
- A real physical webcam was not available to this workspace for validation. Browser fake-camera checks can verify permissions, stream lifecycle and inference wiring only; they cannot validate hazard recognition.

## Temporal behavior

Live boxes are shown when matching same-class boxes recur in at least two of the last three processed samples with IoU ≥ 0.3. The minimum sample interval is configurable, but actual throughput is bounded by model latency. Existing browser history suppresses repeat audible alerts by class during its configured cooldown; this is class-level cooldown, not identity or multi-object tracking. A future evaluation should tune confirmation and cooldown on independently licensed videos and report detection delay and false alarms before changing defaults.
