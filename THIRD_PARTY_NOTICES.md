# Model and third-party notices

## Firewatch YOLO11s fire and smoke detector

- Publisher: Max Nikonov, `leskoont/firewatch`, release `v0.1.0`.
- Model file: `public/models/firewatch-yolo11s.onnx`.
- SHA-256: `1ab25ae6a26e711542e5b5e9670611476719532bc00ef1bd1a1657c01f24c2b4`.
- Classes: index 0 `smoke`; index 1 `fire`.
- Model publisher states that the model weights and code using them are AGPL-3.0. The AGPL-3.0 text is in [LICENSE-AGPL-3.0.txt](LICENSE-AGPL-3.0.txt). Source: https://github.com/leskoont/firewatch
- Training dataset: D-Fire, identified by the model publisher as CC0 1.0. D-Fire contains material collected from third-party sources; dataset publishers note some public-source images retain original providers' terms. This project redistributes the model weights, not the D-Fire image dataset.

The user interface and this integration are intended as an educational prototype. The pretrained model can produce false alarms and misses, and is not certified safety equipment.
