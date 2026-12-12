import base64
import os
from pathlib import Path
from typing import Dict

import cv2
import numpy as np
from ultralytics import YOLO

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
PROJECT_ROOT_DIR = BACKEND_DIR.parent


def _read_env_var(name: str, default: str) -> str:
    """Reads config from process env first, falling back to Smart_Attendance/.env."""
    val = (os.getenv(name) or "").strip()
    if val:
        return val
    for env_path in (BACKEND_DIR / ".env", PROJECT_ROOT_DIR / ".env"):
        if env_path.is_file():
            try:
                for line in env_path.read_text(encoding="utf-8").splitlines():
                    stripped = line.strip()
                    if not stripped or stripped.startswith("#") or "=" not in stripped:
                        continue
                    k, v = stripped.split("=", 1)
                    if k.strip() == name:
                        cleaned = v.strip().strip('"').strip("'")
                        if cleaned:
                            return cleaned
            except Exception:
                pass
    return default


def _resolve_model_path() -> str:
    model_cfg = _read_env_var("YOLO_MODEL", "yolo26n.pt")
    candidate = Path(model_cfg)
    if candidate.is_file():
        return str(candidate)
    backend_candidate = BACKEND_DIR / model_cfg
    if backend_candidate.is_file():
        return str(backend_candidate)
    return model_cfg


MODEL_PATH = _resolve_model_path()
MODEL_NAME = Path(MODEL_PATH).name

# Load YOLO26 once at module startup (never reload per request)
_yolo_model = YOLO(MODEL_PATH)


def count_people_in_image(image_bytes: bytes) -> Dict:
    """
    Runs local YOLO26 person detection on raw image bytes.
    Strictly filters for human detections (classes=[0], conf=0.30).
    Returns headcount, annotated JPEG base64 data URL, average confidence, and notes.
    """
    if not image_bytes:
        raise ValueError("Empty image payload.")

    np_buf = np.frombuffer(image_bytes, dtype=np.uint8)
    frame = cv2.imdecode(np_buf, cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("Unable to decode JPEG/image bytes.")

    results = _yolo_model.predict(frame, classes=[0], conf=0.30, verbose=False)
    result = results[0]
    boxes = result.boxes

    headcount = int(len(boxes)) if boxes is not None else 0
    avg_confidence = 0.0
    if boxes is not None and len(boxes) > 0 and boxes.conf is not None:
        avg_confidence = round(float(boxes.conf.mean().item()), 4)

    # Render clean bounding boxes and a crisp headcount label onto a copy of the frame
    annotated = result.plot()
    label = f"AI Headcount: {headcount}"
    font = cv2.FONT_HERSHEY_SIMPLEX
    (tw, th), _ = cv2.getTextSize(label, font, 0.75, 2)
    cv2.rectangle(annotated, (12, 12), (24 + tw, 28 + th), (15, 23, 42), -1)
    cv2.putText(annotated, label, (18, 20 + th), font, 0.75, (34, 197, 94), 2, cv2.LINE_AA)

    ok, encoded_buf = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if not ok:
        raise ValueError("Failed to encode annotated frame as JPEG.")

    b64_str = base64.b64encode(encoded_buf.tobytes()).decode("ascii")
    return {
        "headcount": headcount,
        "annotated_image_base64": f"data:image/jpeg;base64,{b64_str}",
        "avg_confidence": avg_confidence,
        "confidence": avg_confidence,
        "notes": f"YOLO ({MODEL_NAME}) detected {headcount} person(s) with conf >= 0.30.",
    }
