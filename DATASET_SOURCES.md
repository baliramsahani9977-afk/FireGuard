# Dataset source review

Reviewed 29 November 2026. No dataset images or labels have been downloaded into this repository. The source folders under `datasets/raw/` are intentionally empty. Do not copy data into the app's `public/` tree.

## Candidate sources

| Source | Published content | Detection suitability | Decision |
|---|---|---|---|
| [D-Fire official repository](https://github.com/gaia-solutions-on-demand/DFireDataset) | 21,527 images per the repository's category counts; YOLO boxes; fire, smoke and empty images; the authors provide pre-split files and some surveillance videos. | Best starting point. Map source class 0 `smoke` to target class 1 and source class 1 `fire` to target class 0. | Conditionally usable under the repository's CC0 declaration. Exclude files prefixed `PublicDataset` unless the upstream provider's terms have been checked and recorded. Keep the official train/validation/test membership as provenance; do not assume it prevents same-video leakage. |
| [D-Fire Kaggle mirror](https://www.kaggle.com/datasets/sayedgamal99/smoke-fire-detection-yolo) | Described by D-Fire's own repository as a ready-to-use mirror. | Likely the same D-Fire labels; not a separate source or independent evaluation set. | Do not use as a second source. The Kaggle page's specific license metadata could not be verified in this review. Prefer the official D-Fire source and retain its license/caveat records. |
| [CCTV Fire & Smoke sample on Hugging Face](https://huggingface.co/datasets/Simuletic/CCTV-Smoke-Fire-Emergency-Detection-Dataset) | 240 synthetic 1,024×1,024 images; YOLO boxes for fire and smoke; source describes 48 scene setups and five images per setup. The free sample has no hard-negative scenes. | Box labels are suitable for noncommercial experiments. The images are synthetic and the sample alone cannot teach the model to reject fog, steam, dust, lights or reflections. | Optional noncommercial-only supplement, only while the project and resulting weights remain noncommercial and attribution is kept. It cannot be used for commercial distribution under the sample terms. Do not use its 240 images as the independent test set. |
| [Fire Recognition Image Dataset, Mendeley v4](https://data.mendeley.com/datasets/7jk6xh7h6w/4) | The record describes real fire, smoke, safe-fire and artificial-fire image folders, with original and augmented counts. Its related article describes per-image class/source-video metadata. | No object-localization boxes are documented in the reviewed record. Classification labels are not valid detection boxes. Augmented variants and frames from one source video also need grouping. | Do not use for object-detection training unless the downloaded version is inspected and genuine box annotations are present. It may support a separate image-classification experiment, which is outside this pipeline. |

## Data intake rules

1. Read the terms again at download time and save the license text, source URL, version, retrieval date and archive SHA-256 alongside each raw source. The review above is not a substitute for the source terms.
2. Put original archives and extracted source files only under `datasets/raw/<source>/`. Never edit their annotations in place.
3. Record per-image provenance and source/video group IDs before processing. A missing group ID means the item cannot enter a leakage-controlled train/validation/test split.
4. Keep transformed images and remapped annotations under `datasets/processed/`. Record the exact source-to-target class map. Never manufacture boxes for image-level labels.
5. Do not add generated, stock, or unverified images as training labels. A negative scene is usable only if it has been inspected and has no target object.

## Target detection classes

The processed dataset must use this exact mapping:

```yaml
names:
  0: fire
  1: smoke
```

Retain empty label files for verified normal scenes. Do not label sunlight, clouds, fog, steam, dust, reflections, lights or artificial flames as fire/smoke. If they are confirmed target-free, retain them as negative scenes with empty detection labels.


## Additional MIVIA video and image sources reviewed for the live-camera task

| Source | Published format/labels | License and access review | Intake decision |
|---|---|---|---|
| [LFDN](https://mivia.unisa.it/large-fire-dataset-with-negative-samples-lfdn/) | 36,554 images with flame/smoke boxes and 4,154 hard-negative scenes. The public page does not state the archive format. | The MIVIA download portal requires a registered account; the public page does not state a data-reuse license. | Not downloaded. Request terms first; promising object-detection candidate if permission is granted. |
| [ONFIRE 2025](https://mivia.unisa.it/onfire2025/) | More than 300 videos; class/video labels and an integer ignition timestamp, not bounding boxes. | Training data is provided after contacting contest organizers. Public page does not state a reuse license; the test set is private. | Not downloaded. Could support video-level event timing evaluation after permission, but must not be converted to object boxes. |
| [MIVIA Smoke Detection](https://mivia.unisa.it/datasets/video-analysis-datasets/smoke-detection-dataset/) | 149 videos of about 15 minutes each; smoke/cloud/reflection challenges. No box labels documented on the public page. | Registration required for download; no reuse license stated on the public page. | Not downloaded. Candidate video-level evaluation only after permission and review. |
| [MIVIA Fire Detection](https://mivia.unisa.it/datasets/video-analysis-datasets/fire-detection-dataset/) | 31 videos: 14 fire-positive and 17 negative, including red moving objects, smoke-like scenes and clouds. Video-level labels only. | Registration required; some videos were acquired in real environments and others were downloaded from the web. No reuse license stated. | Not downloaded. Candidate video-level evaluation only after original-source rights are checked. |

The MIVIA portal says datasets are available to registered users, and the ONFIRE page says the organizers provide its training data on request. No account registration or external email request was made. The datasets were not locally inspected or evaluated.
