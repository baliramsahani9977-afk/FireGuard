# Dataset license and use review

Reviewed 29 November 2026 for this educational, noncommercial prototype. Source licenses apply to the data, not automatically to other code or model weights. Verify terms again before each download or redistribution.

| Source | Terms found | What that permits here | Caveats / action |
|---|---|---|---|
| D-Fire official | Repository includes a [CC0 1.0 license](https://github.com/gaia-solutions-on-demand/DFireDataset/blob/master/LICENSE). | The authors release their dataset collection for broad reuse, including research and adaptation. | The [README](https://github.com/gaia-solutions-on-demand/DFireDataset#public-dataset-images) says images named with the `PublicDataset` prefix come from third-party sources and remain subject to original providers' terms. Keep those out until individually cleared. The license file also disclaims clearing third-party rights. |
| D-Fire Kaggle mirror | D-Fire links to it as a ready-to-use copy; Kaggle page license metadata was not readable/verified in this review. | None assumed from the mirror alone. | Do not download until the actual Kaggle dataset license and provenance are visible. It duplicates D-Fire and adds no independent evidence. |
| Simuletic Hugging Face free sample | Dataset card declares [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). | Noncommercial research/adaptation with attribution and license notice. This is compatible only with the prototype's current educational, noncommercial scope. | Do not use for commercial training, products, or commercial model distribution. The full dataset has separate paid research/commercial terms. The 240-image sample is synthetic and omits the full set's hard negatives. |
| Mendeley Fire Recognition v4 | Dataset record declares [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); its [related article](https://pmc.ncbi.nlm.nih.gov/articles/PMC13157024/) says the corpus contains YouTube video frames and augmented variants. | Attribution-based reuse is declared for the deposited dataset. | The released images are class-folder data; the reviewed record does not document object boxes. Do not invent boxes or turn class labels into localization labels. Preserve source-video IDs and original/augmented flags if used for a separate classification study. |

## Current intake status

No source dataset was downloaded. The Kaggle mirror's license is unresolved; Mendeley's record is not a documented object-detection annotation set; the Hugging Face sample is only a small noncommercial synthetic supplement; and D-Fire's third-party-prefixed subset needs source-level review. The full D-Fire archive is large and this laptop is not suitable for training it locally. This is an explicit intake decision, not a claim that the datasets are unusable.

If a future use conflicts with a source's restrictions, exclude that source before building the processed split. Do not try to make restricted data permissible by mixing it with CC0 data.


## Additional sources: MIVIA terms and access

The public MIVIA pages for [LFDN](https://mivia.unisa.it/large-fire-dataset-with-negative-samples-lfdn/), [ONFIRE 2025](https://mivia.unisa.it/onfire2025/), [Smoke Detection](https://mivia.unisa.it/datasets/video-analysis-datasets/smoke-detection-dataset/) and [Fire Detection](https://mivia.unisa.it/datasets/video-analysis-datasets/fire-detection-dataset/) do not state an explicit reuse license. MIVIA's [download portal](https://mivia.unisa.it/datasets-request/) requires account registration; ONFIRE training data is requested from the organizers. Some MIVIA fire videos are web-sourced. We therefore do not assume that citation alone grants training, redistribution or model-distribution rights. None of these archives was downloaded. Obtain written terms and inspect the source-level rights before intake.

ONFIRE's ignition timestamps and positive/negative video labels are valid only for video-level event evaluation/training methods designed for those labels. They must not be fabricated into fire/smoke boxes.
