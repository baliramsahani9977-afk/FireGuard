# Training guide

## Status and recommended environment

No training run has been started and no new checkpoint exists. The inspected host reports an Intel Core 5 120U, 12 logical CPUs, 8 GiB RAM with about 0.75 GiB free at inspection time, about 379 GiB free on its reported workspace volume, and no `nvidia-smi`, Python, PyTorch or Ultralytics installation. Windows denied the direct WMI GPU query, so a discrete GPU could not be positively ruled out; none is exposed to this workspace. The available memory makes installing the training stack and loading the full dataset locally unsafe and unreliable.

Use a fresh Google Colab or equivalent managed GPU notebook with a T4/L4-class GPU, 16+ GiB system RAM, and enough persistent disk for the source archive, extracted data, checkpoints and ONNX export. Save checkpoints and manifests to persistent storage. Do not upload restricted data to a shared notebook or public bucket. For reproducibility, record provider, GPU model, Python/CUDA/Ultralytics versions and the exact dataset archive hashes.

## Proposed model

Fine-tune pretrained Ultralytics YOLO11n detection weights (`yolo11n.pt`) at 640 px. Nano is a practical first transfer-learning baseline for the existing browser's 640×640 input and raw YOLO output decoder. The YOLO11 family supports detection and ONNX export; the export must still be compared with the trained model before replacing the bundled model. Ultralytics is AGPL-3.0; review its terms for any distribution. This is a research prototype, not a deployment recommendation.

Use `fire=0`, `smoke=1` in the processed dataset and the trained checkpoint. The existing Firewatch browser model has the reverse class order, so never replace it without updating the browser class map and rerunning output parity checks.

## Data preparation

1. Keep source archives, extracted images and original labels under `datasets/raw/`; make these folders read-only after extraction. Store `source.json` with URL, version, retrieval date, license text, archive SHA-256, extraction tool/version and any exclusions.
2. Produce a source manifest with one row per image: relative path, dataset/source, original split, source-video/scene group ID, license/provenance status, file SHA-256, dimensions, annotation path and original/augmented indicator where available.
3. Verify image decoding, label/image pairing, finite normalized YOLO coordinates, class IDs, empty-label negatives and class counts. Report corrupt images and invalid labels; quarantine them in a separate audit report, never silently repair or delete raw files.
4. Detect exact and perceptual duplicate images. Group duplicate clusters and all frames from the same source video/scene together. Fail closed when a source group is unknown; do not infer that adjacent filenames prove independent videos.
5. Split by group, not by frame: 70% train, 15% validation, 15% independent test, with a fixed seed and written manifests. Check that no group, exact hash or near-duplicate cluster crosses splits. Keep the official D-Fire split labels in the provenance manifest, but do not assume those splits are source-video independent.
6. Use licensed LFDN box annotations as a high-value hard-negative source only after written reuse terms are obtained; map its flame label to target `fire`. ONFIRE ignition timestamps and MIVIA video-level positive/negative labels are for video-event evaluation, not detector boxes. Do not create per-frame boxes from ignition times.
7. Remap labels without modifying raw annotations: D-Fire `0 smoke, 1 fire` becomes target `1 smoke, 0 fire`; the Simuletic card says `0 fire, 1 smoke`, which already matches. Verify source YAML before applying either map.
8. Keep `datasets/processed/` separate from `datasets/raw/`. Do not put the independent test split in the training YAML or use it to tune thresholds.

## Transfer-learning recipe

After the provenance, license and split checks pass, a first run can use:

```python
from ultralytics import YOLO

model = YOLO("yolo11n.pt")  # pretrained COCO weights; replace classes through fine-tuning
model.train(
    data="datasets/processed/fire-smoke/data.yaml",
    imgsz=640,
    epochs=100,
    patience=15,
    batch=8,             # lower if the selected GPU runs out of memory
    device=0,
    seed=42,
    deterministic=True,
    save=True,
    save_period=5,
    plots=True,
    project="training/runs",
    name="fire-smoke-yolo11n",
    degrees=5.0,
    translate=0.1,
    scale=0.4,
    fliplr=0.5,
    flipud=0.0,
    hsv_h=0.015,
    hsv_s=0.5,
    hsv_v=0.3,
    mosaic=0.5,
    close_mosaic=10,
)
```

This is a proposed starting configuration, not a completed or validated run. Review sample augmentations with boxes overlaid before training. Avoid vertical flips, aggressive rotations, perspective or synthetic haze unless visual review shows that they preserve realistic fire/smoke geometry and do not alter labels. Normal scenes must remain negative images, not be relabeled as either class.

Save `best.pt`, `last.pt`, periodic checkpoints, `args.yaml`, per-epoch CSV, plots, console log, package lock/environment export, split manifests and source hashes. Record train and validation losses and per-class precision/recall/mAP50 and mAP50-95. Select thresholds on validation only, then freeze them before evaluating the independent test set.

## ONNX export and parity

Use the selected best checkpoint and a static 640×640, batch-1, FP32 export with raw output and no embedded NMS. YOLO11 detection exports are expected to use raw `4 + number_of_classes` channels over feature locations (for 2 classes at 640, the expected shape is typically `[1,6,8400]`). Confirm this from the actual graph; do not assume it from the architecture name.

Run the same independent images through PyTorch and ONNX with matching RGB conversion, 640 letterbox, padding, normalization, confidence thresholds and class-aware NMS. Compare matched boxes and scores, write the maximum/mean confidence difference and box IoU distribution, and investigate discrepancies before deployment. Test smoke-only, fire-only, both, and verified normal scenes. Only then copy the ONNX model to `public/models/`, record its hash and update `src/ai/inference/onnx.ts` class names/contract. Keep the current Firewatch model as the rollback baseline until parity and independent-video evaluation pass.

Ultralytics' official [training guide](https://docs.ultralytics.com/modes/train), [YOLO11 model guide](https://docs.ultralytics.com/models/yolo11) and [export guide](https://docs.ultralytics.com/modes/export) describe the supported training, checkpoint and ONNX workflows. Their current options can change; pin the exact version used in the run.
