from pathlib import Path
import random

root = Path.home() / "Downloads" / "D-Fire"
project = Path.cwd()
out = project / "datasets"
out.mkdir(exist_ok=True)

extensions = {".jpg", ".jpeg", ".png", ".bmp"}
images = sorted(
    p for p in (root / "train" / "images").rglob("*")
    if p.is_file() and p.suffix.lower() in extensions
)

if not images:
    raise SystemExit("ERROR: No training images found.")

valid = []
errors = []

for image in images:
    label = root / "train" / "labels" / (image.stem + ".txt")
    if not label.exists():
        errors.append(f"Missing label: {image.name}")
        continue

    for line_no, line in enumerate(label.read_text().splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split()
        try:
            if len(parts) != 5:
                raise ValueError("Expected 5 values")
            cls = int(parts[0])
            coords = [float(x) for x in parts[1:]]
            if cls not in (0, 1):
                raise ValueError(f"Unexpected class {cls}")
            if not all(0 <= x <= 1 for x in coords):
                raise ValueError("Coordinates outside 0-1")
            if coords[2] <= 0 or coords[3] <= 0:
                raise ValueError("Invalid box size")
        except Exception as e:
            errors.append(f"{image.name}, line {line_no}: {e}")

    valid.append(image)

if errors:
    print("DATASET CHECK FAILED. First 15 issues:")
    print("\n".join(errors[:15]))
    raise SystemExit(f"Total issues: {len(errors)}")

random.Random(42).shuffle(valid)
val_count = max(1, round(len(valid) * 0.15))
val_images = valid[:val_count]
train_images = valid[val_count:]

(out / "dfire_train.txt").write_text(
    "\n".join(p.as_posix() for p in train_images) + "\n"
)
(out / "dfire_val.txt").write_text(
    "\n".join(p.as_posix() for p in val_images) + "\n"
)

yaml = f"""path: {root.as_posix()}
train: {(out / 'dfire_train.txt').as_posix()}
val: {(out / 'dfire_val.txt').as_posix()}
test: test/images

names:
  0: smoke
  1: fire
"""
(out / "dfire.yaml").write_text(yaml)

print("DATASET PREPARATION SUCCESSFUL")
print("Training images:", len(train_images))
print("Validation images:", len(val_images))
print("Test images kept separate:", len(list((root / "test" / "images").glob("*"))))
print("Configuration:", out / "dfire.yaml")
