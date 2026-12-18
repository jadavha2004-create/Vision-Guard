# Custom YOLO Training Guide (Adding Goat, Wild Boar, Nilgai, Monkey, etc.)

The default model (`yolov8n.pt`) uses the **COCO dataset**, which includes these farm/perimeter animal classes out of the box:
- `cow`, `sheep`, `horse`, `dog`, `cat`, `bear`, `elephant`, `bird`

Notice that **COCO does NOT have `goat`, `buffalo`, `wild_boar`, `nilgai`, or `monkey`**.  
If you need to detect goats or regional crop-raiding animals specifically (as shown in the diagram with `[COW: 94%]` and `[GOAT: 91%]`), follow these 4 steps to swap in a custom YOLO model with zero code changes.

---

## 1. Prepare Dataset (YOLOv8 Format)
Collect or export labeled images (e.g., from **Roboflow Universe** searching for `farm animals yolov8`, `goat cow detection`, or `wild boar detection`) in **YOLOv8 format**:

```text
dataset/
├── data.yaml
├── train/images/ & train/labels/
├── valid/images/ & valid/labels/
└── test/images/  & test/labels/
```

---

## 2. Train on Google Colab or a GPU Laptop
Do **not** train on the Raspberry Pi 5 — train on a free Colab T4 GPU or PC, then copy only the resulting `.pt` file to the Pi 5.

```bash
pip install ultralytics
yolo detect train model=yolov8n.pt data=dataset/data.yaml epochs=50 imgsz=640 batch=16 name=farmguard_custom
```

After training completes, grab:
```text
runs/detect/farmguard_custom/weights/best.pt
```

*(Optional speed boost on Pi 5: export to NCNN format with `yolo export model=best.pt format=ncnn imgsz=320` for ~2–3× faster CPU inference.)*

---

## 3. Deploy to Raspberry Pi 5
1. Copy `best.pt` to `pi5/models/farmguard_custom.pt`.
2. Edit `pi5/config/config.yaml`:

```yaml
detector:
  model_path: "models/farmguard_custom.pt"
  imgsz: 320
  confidence_threshold: 0.45
  target_classes:
    - "cow"
    - "goat"
    - "sheep"
    - "wild_boar"
    - "dog"
```

3. Ensure matching `.wav` filenames exist in `pi5/sounds/` and are listed under `audio.class_sounds` in `pi5/config/config.yaml`.

---

## 4. Verify Immediately
```bash
cd pi5
source .venv/bin/activate
python -m farmguard.main --image /path/to/goat_photo.jpg --show
```
