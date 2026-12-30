# Browser inference integration checks

## Model load

- Artifact: `public/models/firewatch-yolo11s.onnx`, Firewatch v0.1.0.
- Expected SHA-256: `1ab25ae6a26e711542e5b5e9670611476719532bc00ef1bd1a1657c01f24c2b4`.
- Downloaded artifact matched that digest.
- ONNX Runtime Web WASM created a session with input `images`, output `output0`; a real `[1,3,640,640]` float32 input returned `[1,6,8400]`.
- Verified local Vite routes returned HTTP 200 for both the app and `/models/firewatch-yolo11s.onnx` (37,929,842 bytes).

## Shared detect() pipeline spot-checks

The exact `src/ai/inference/onnx.ts` `loadModelBytes()` and `detect()` functions were run with ONNX Runtime Web and a Canvas-compatible image source. Test images came from the D-Fire test split (CC0 1.0); annotations use class 0 = smoke and class 1 = fire. These are a few integration samples, not an independent benchmark.

| D-Fire example | Ground-truth labels | Browser pipeline result |
|---|---|---|
| `AoF06723.jpg` | none | No detections |
| `AoF08225.jpg` | smoke only | Smoke, score 0.570; no fire |
| `AoF07738.jpg` | fire only | Fire, score 0.781; also smoke score 0.524 (false positive on this fire-only frame) |
| `AoF07718.jpg` | fire and smoke | Both classes; highest fire score 0.840, highest smoke score 0.822 |

The scores and boxes above are raw model-derived outputs after the documented thresholds and NMS; no detections were inserted. In particular, the fire-only sample demonstrates that class errors occur. Do not treat the app as a safety alarm.

## Production browser checks

- Edge loaded the bundled model and ran image inference, returning model scores for smoke and fire on the uploaded sample.
- A 6.7-second WebM made from the same sample image produced five model boxes through the video page. This confirms integration, not general video accuracy.
- Live monitoring started with a browser test camera and completed inference in about 0.95?1.02 seconds per sample. The test camera verifies browser plumbing only; it does not test hazard recognition.
- Short clips with only one decoded sample show raw model results with an explicit unconfirmed label. Longer clips and live camera boxes require recurrence in two of the last three samples.

## Build

`npm run build` passes. Vite warns that the JavaScript chunk is above 500 kB and ONNX Runtime's WASM-only WebAssembly asset is about 14.8 MB. The detector model itself is about 37.9 MB; initial model load therefore needs time and local storage/network bandwidth from the app server.
