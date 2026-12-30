# Model card

## Current application model

- Name: Firewatch YOLO11s, release v0.1.0.
- Status: existing pretrained baseline; this task did not train or replace it.
- Weights: `public/models/firewatch-yolo11s.onnx`.
- Classes: source order `0 smoke`, `1 fire`.
- Input: float32 RGB NCHW `[1,3,640,640]`, letterboxed and normalized to `[0,1]`.
- Output: raw YOLO tensor `[1,6,8400]`; browser adapter applies confidence thresholds, NMS and coordinate restoration.
- Runtime: ONNX Runtime Web, WASM provider.
- License: publisher identifies model/weights as AGPL-3.0; see `THIRD_PARTY_NOTICES.md`.
- Intended use: educational fire/smoke review only.
- Not suitable for: certified alarm use, emergency decisions, petrol stations or any guaranteed detection task.

## Known limitations and evidence

The publisher trained on D-Fire and reports weaker fire performance for small objects and confusion between smoke and visually similar fog, steam or dust. The app's four D-Fire spot checks are recorded in `MODEL_EVALUATION_NOTES.md`; one fire-only image also produced a smoke false positive. These are integration examples, not a representative benchmark.

## Candidate retrained model

No candidate has been trained. The proposed starting point is pretrained YOLO11n, subject to dataset rights, group-safe splits, cloud training, independent evaluation and ONNX parity. Do not describe it as FIREGUARD's model or publish metrics until a run and its artifacts exist. Any future model card must state exact data versions/licenses, excluded files, split manifests, training configuration, class mapping, thresholds, test results, export parity, known errors and the resulting model license.
