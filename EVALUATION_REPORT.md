# Evaluation report

## Status

**No new training or independent test-video evaluation has been completed. No new accuracy, precision, recall, mAP or detection-delay claim is made.** The inspected workspace could not support a responsible training run: it had about 0.75 GiB RAM free, no Python/PyTorch/Ultralytics tooling, and no GPU training runtime exposed. A cloud GPU environment is proposed in `TRAINING_GUIDE.md`.

## Existing browser model spot checks

These are small integration checks of the current Firewatch ONNX model, not new evaluation results and not a substitute for an independent test set:

| Sample | Expected label | Observed model output |
|---|---|---|
| `AoF06723.jpg` | Normal / no annotations | No boxes passed thresholds |
| `AoF08225.jpg` | Smoke | Smoke score 0.570 |
| `AoF07738.jpg` | Fire | Fire score 0.781; smoke score 0.524 was a false positive |
| `AoF07718.jpg` | Fire and smoke | Highest fire score 0.840; highest smoke score 0.822 |

The outputs and limitations are also recorded in `MODEL_EVALUATION_NOTES.md`. Scores are model scores, not calibrated probabilities.

## Required evaluation before a new model is integrated

1. Freeze a source-group-disjoint test set and report image-level TP/FP/FN, per-class precision/recall/F1 and mAP50/mAP50-95 with class counts and confidence thresholds.
2. Use independent surveillance videos, not sampled frames from training videos. Preserve video IDs and source licenses. Report per-video and per-event detection consistency, first-detection delay, missed events and false alarms per hour.
3. Stratify results by lighting, distance, camera type, smoke-only/fire-only/both and hard negatives (clouds, sunlight, fog, steam, dust, reflections and lights).
4. Freeze thresholds using validation only. Do not tune on the independent test set.
5. Compare PyTorch and ONNX outputs on the exact same decoded frames and preprocessing. Record output shapes, matched-box IoU, score differences, class order and model hash.

No real fire/smoke should be created to test the system. Use licensed existing recordings and keep certified alarms active.

## Additional independent-video candidates

MIVIA Fire Detection (31 videos with 14 positive and 17 negative recordings) and MIVIA Smoke Detection (149 long recordings) look useful for independent video testing because they contain hard negatives such as red moving objects, clouds and reflections. No videos were downloaded or tested: MIVIA requires registration, the public pages do not state reuse rights, and some fire videos are web-sourced. ONFIRE 2025 provides event-time and video-level labels by organizer request; its ignition timestamps are appropriate for event-delay scoring, not bounding-box metrics. Obtain permissions and preserve video-level group splits before using any of these sources.

LFDN advertises 4,154 negative scenes among 36,554 box-annotated images, making it a strong candidate for difficult-negative training and image evaluation, but its public page did not show a reuse license and the download requires MIVIA registration. No archive has been obtained.
