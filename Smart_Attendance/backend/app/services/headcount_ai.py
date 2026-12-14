import base64
import importlib.util
import os
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

try:
    import onnxruntime as ort
    ORT_AVAILABLE = True
except Exception:
    ort = None  # type: ignore
    ORT_AVAILABLE = False

ULTRALYTICS_AVAILABLE = importlib.util.find_spec("ultralytics") is not None
YOLO = None  # Loaded lazily inside _init_pt_model() only when needed

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
PROJECT_ROOT_DIR = BACKEND_DIR.parent
PERSON_CLASS_ID = 0
DEFAULT_CONF_THRESH = 0.30
DEFAULT_IOU_THRESH = 0.45
INPUT_SIZE = 640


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


def _resolve_model_paths() -> Tuple[str, str]:
    """Resolves both .pt and .onnx model paths relative to Smart_Attendance/backend."""
    model_cfg = _read_env_var("YOLO_MODEL", "yolo26n.pt")
    raw_path = Path(model_cfg)
    if not raw_path.is_file():
        candidate = BACKEND_DIR / model_cfg
        if candidate.is_file():
            raw_path = candidate

    if raw_path.suffix.lower() == ".onnx":
        onnx_path = raw_path
        pt_path = raw_path.with_suffix(".pt")
    else:
        pt_path = raw_path
        onnx_path = raw_path.with_suffix(".onnx")

    if not onnx_path.is_file() and (BACKEND_DIR / "yolo26n.onnx").is_file():
        onnx_path = BACKEND_DIR / "yolo26n.onnx"

    return str(pt_path), str(onnx_path)


PT_MODEL_PATH, ONNX_MODEL_PATH = _resolve_model_paths()
ENGINE_PREF = _read_env_var("HEADCOUNT_ENGINE", "auto").lower()

_model_lock = threading.Lock()
_yolo_model = None
_ort_session = None
_ort_input_name: Optional[str] = None


def _init_ort_session():
    """Lazily creates and caches a memory-safe CPU InferenceSession for ONNX."""
    global _ort_session, _ort_input_name
    if _ort_session is not None:
        return _ort_session
    with _model_lock:
        if _ort_session is not None:
            return _ort_session
        if not ORT_AVAILABLE:
            raise RuntimeError("onnxruntime is not installed.")
        if not Path(ONNX_MODEL_PATH).is_file():
            raise FileNotFoundError(f"ONNX model file not found: {ONNX_MODEL_PATH}")

        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = 2
        sess_opts.inter_op_num_threads = 1
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        _ort_session = ort.InferenceSession(
            ONNX_MODEL_PATH,
            sess_options=sess_opts,
            providers=["CPUExecutionProvider"],
        )
        _ort_input_name = _ort_session.get_inputs()[0].name
        return _ort_session


def _init_pt_model():
    """Lazily imports ultralytics and caches PyTorch YOLO26 on first request."""
    global _yolo_model, YOLO
    if _yolo_model is not None:
        return _yolo_model
    with _model_lock:
        if _yolo_model is not None:
            return _yolo_model
        if not ULTRALYTICS_AVAILABLE:
            raise RuntimeError("ultralytics is not installed.")
        if YOLO is None:
            from ultralytics import YOLO as _UltralyticsYOLO
            YOLO = _UltralyticsYOLO
        _yolo_model = YOLO(PT_MODEL_PATH)
        return _yolo_model


def _select_active_engine() -> str:
    """
    Determines which inference engine will be lazily initialized on first use
    based on HEADCOUNT_ENGINE ('auto' | 'onnx' | 'pt') and installed packages/files.
    Does NOT load the model at startup.
    """
    if ENGINE_PREF == "onnx":
        return "onnx"

    if ENGINE_PREF == "pt":
        if ULTRALYTICS_AVAILABLE and Path(PT_MODEL_PATH).is_file():
            return "pt"
        return "onnx"

    # 'auto': prefer ONNX when ultralytics or .pt is absent (Render), else local PT
    if not ULTRALYTICS_AVAILABLE or not Path(PT_MODEL_PATH).is_file():
        return "onnx"

    return "pt"


ACTIVE_ENGINE = _select_active_engine()
MODEL_NAME = Path(ONNX_MODEL_PATH if ACTIVE_ENGINE == "onnx" else PT_MODEL_PATH).name


def _letterbox(
    frame: np.ndarray,
    new_shape: Tuple[int, int] = (INPUT_SIZE, INPUT_SIZE),
    color: Tuple[int, int, int] = (114, 114, 114),
) -> Tuple[np.ndarray, float, Tuple[int, int]]:
    """
    Aspect-ratio-preserving resize + symmetric padding with gray (114).
    Returns (padded_bgr, scale_ratio, (pad_left, pad_top)).
    """
    orig_h, orig_w = frame.shape[:2]
    ratio = min(new_shape[0] / orig_h, new_shape[1] / orig_w)
    new_w = int(round(orig_w * ratio))
    new_h = int(round(orig_h * ratio))

    dw = (new_shape[1] - new_w) / 2.0
    dh = (new_shape[0] - new_h) / 2.0

    if (orig_w, orig_h) != (new_w, new_h):
        resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    else:
        resized = frame

    top = int(round(dh - 0.1))
    bottom = int(round(dh + 0.1))
    left = int(round(dw - 0.1))
    right = int(round(dw + 0.1))

    padded = cv2.copyMakeBorder(
        resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=color
    )
    return padded, ratio, (left, top)


def _preprocess_onnx(frame: np.ndarray) -> Tuple[np.ndarray, float, Tuple[int, int]]:
    padded, ratio, pad = _letterbox(frame, (INPUT_SIZE, INPUT_SIZE))
    rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
    chw = np.transpose(rgb, (2, 0, 1)).astype(np.float32) / 255.0
    blob = np.ascontiguousarray(np.expand_dims(chw, axis=0), dtype=np.float32)
    return blob, ratio, pad


def _postprocess_onnx(
    outputs: List[np.ndarray],
    orig_shape: Tuple[int, int],
    ratio: float,
    pad: Tuple[int, int],
    conf_thresh: float = DEFAULT_CONF_THRESH,
    iou_thresh: float = DEFAULT_IOU_THRESH,
) -> Tuple[List[Tuple[int, int, int, int]], List[float]]:
    """
    Supports both:
    - Raw YOLO export layout (1, 84, N) -> [cx, cy, w, h, class0..class79] with NMS
    - End-to-end NMS-free layout (1, N, 6) -> [x1, y1, x2, y2, score, class_id]
    Filters strictly for class_id == 0 (person) at conf >= 0.30 and maps boxes back
    to original image coordinates.
    """
    orig_h, orig_w = orig_shape
    pad_left, pad_top = pad

    pred = np.asarray(outputs[0])
    if pred.ndim == 3:
        pred = pred[0]

    kept_boxes: List[Tuple[int, int, int, int]] = []
    kept_scores: List[float] = []

    if pred.ndim != 2 or pred.size == 0:
        return kept_boxes, kept_scores

    # Case 1: End-to-end NMS-free format (N, 6) -> [x1, y1, x2, y2, score, class_id]
    if pred.shape[1] == 6:
        for row in pred:
            score = float(row[4])
            cls_id = int(round(float(row[5])))
            if cls_id != PERSON_CLASS_ID or score < conf_thresh:
                continue
            x1 = int(np.clip((float(row[0]) - pad_left) / ratio, 0, orig_w))
            y1 = int(np.clip((float(row[1]) - pad_top) / ratio, 0, orig_h))
            x2 = int(np.clip((float(row[2]) - pad_left) / ratio, 0, orig_w))
            y2 = int(np.clip((float(row[3]) - pad_top) / ratio, 0, orig_h))
            if x2 > x1 and y2 > y1:
                kept_boxes.append((x1, y1, x2, y2))
                kept_scores.append(score)
        return kept_boxes, kept_scores

    # Case 2: Raw YOLO layout (84, 8400) -> transpose to (8400, 84)
    if pred.shape[0] in (84, 85) and pred.shape[1] not in (84, 85):
        pred = pred.T
    elif pred.shape[0] < pred.shape[1] and pred.shape[0] not in (6,):
        pred = pred.T

    if pred.shape[1] < 5:
        return kept_boxes, kept_scores

    cls_scores = pred[:, 4:]
    best_cls = np.argmax(cls_scores, axis=1)
    person_scores = cls_scores[:, PERSON_CLASS_ID]
    mask = (best_cls == PERSON_CLASS_ID) & (person_scores >= conf_thresh)

    filtered = pred[mask]
    scores = person_scores[mask]
    if filtered.shape[0] == 0:
        return kept_boxes, kept_scores

    # Convert [cx, cy, bw, bh] -> [x, y, bw, bh] for cv2.dnn.NMSBoxes
    cx = filtered[:, 0]
    cy = filtered[:, 1]
    bw = filtered[:, 2]
    bh = filtered[:, 3]
    x1_arr = cx - bw / 2.0
    y1_arr = cy - bh / 2.0

    nms_boxes = np.stack([x1_arr, y1_arr, bw, bh], axis=1).tolist()
    nms_scores = scores.astype(float).tolist()

    indices = cv2.dnn.NMSBoxes(nms_boxes, nms_scores, conf_thresh, iou_thresh)
    if len(indices) == 0:
        return kept_boxes, kept_scores

    flat_idx = np.asarray(indices).reshape(-1).tolist()
    for idx in flat_idx:
        bx, by, w_box, h_box = nms_boxes[idx]
        x1 = int(np.clip((bx - pad_left) / ratio, 0, orig_w))
        y1 = int(np.clip((by - pad_top) / ratio, 0, orig_h))
        x2 = int(np.clip((bx + w_box - pad_left) / ratio, 0, orig_w))
        y2 = int(np.clip((by + h_box - pad_top) / ratio, 0, orig_h))
        if x2 > x1 and y2 > y1:
            kept_boxes.append((x1, y1, x2, y2))
            kept_scores.append(float(nms_scores[idx]))

    return kept_boxes, kept_scores


def _annotate_and_encode(
    frame: np.ndarray,
    boxes: List[Tuple[int, int, int, int]],
    scores: List[float],
    engine_label: str,
) -> Dict:
    """Draws green bounding boxes + headcount badge and encodes as base64 JPEG."""
    annotated = frame.copy()
    for (x1, y1, x2, y2), score in zip(boxes, scores):
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (34, 197, 94), 2)
        tag = f"person {score:.2f}"
        (tw, th), _ = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        ty = max(y1 - 6, th + 6)
        cv2.rectangle(annotated, (x1, ty - th - 4), (x1 + tw + 6, ty + 2), (34, 197, 94), -1)
        cv2.putText(
            annotated, tag, (x1 + 3, ty - 2),
            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (15, 23, 42), 1, cv2.LINE_AA,
        )

    headcount = len(boxes)
    avg_confidence = round(float(sum(scores) / headcount), 4) if headcount > 0 else 0.0

    banner = f"AI Headcount: {headcount}"
    font = cv2.FONT_HERSHEY_SIMPLEX
    (btw, bth), _ = cv2.getTextSize(banner, font, 0.75, 2)
    cv2.rectangle(annotated, (12, 12), (24 + btw, 28 + bth), (15, 23, 42), -1)
    cv2.putText(annotated, banner, (18, 20 + bth), font, 0.75, (34, 197, 94), 2, cv2.LINE_AA)

    ok, encoded_buf = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if not ok:
        raise ValueError("Failed to encode annotated frame as JPEG.")

    b64_str = base64.b64encode(encoded_buf.tobytes()).decode("ascii")
    return {
        "headcount": headcount,
        "annotated_image_base64": f"data:image/jpeg;base64,{b64_str}",
        "avg_confidence": avg_confidence,
        "confidence": avg_confidence,
        "notes": f"YOLO ({engine_label}) detected {headcount} person(s) with conf >= 0.30.",
    }


def _decode_frame(image_bytes: bytes) -> np.ndarray:
    if not image_bytes:
        raise ValueError("Empty image payload.")
    np_buf = np.frombuffer(image_bytes, dtype=np.uint8)
    frame = cv2.imdecode(np_buf, cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("Unable to decode JPEG/image bytes.")
    return frame


def count_people_with_onnx(image_bytes: bytes) -> Dict:
    """Runs YOLO26 inference strictly via onnxruntime (no ultralytics/PyTorch)."""
    frame = _decode_frame(image_bytes)
    session = _init_ort_session()
    input_name = session.get_inputs()[0].name
    blob, ratio, pad = _preprocess_onnx(frame)
    outputs = session.run(None, {input_name: blob})
    boxes, scores = _postprocess_onnx(outputs, frame.shape[:2], ratio, pad)
    return _annotate_and_encode(frame, boxes, scores, f"{Path(ONNX_MODEL_PATH).name} / onnxruntime")


def count_people_with_pt(image_bytes: bytes) -> Dict:
    """Runs YOLO26 inference via local ultralytics PyTorch model."""
    frame = _decode_frame(image_bytes)
    model = _init_pt_model()
    results = model.predict(frame, classes=[PERSON_CLASS_ID], conf=DEFAULT_CONF_THRESH, verbose=False)
    result = results[0]
    boxes_obj = result.boxes

    boxes: List[Tuple[int, int, int, int]] = []
    scores: List[float] = []
    if boxes_obj is not None and len(boxes_obj) > 0:
        xyxy = boxes_obj.xyxy.cpu().numpy()
        confs = boxes_obj.conf.cpu().numpy()
        for row, sc in zip(xyxy, confs):
            boxes.append((int(row[0]), int(row[1]), int(row[2]), int(row[3])))
            scores.append(float(sc))

    return _annotate_and_encode(frame, boxes, scores, f"{Path(PT_MODEL_PATH).name} / ultralytics")


def count_people_in_image(image_bytes: bytes) -> Dict:
    """
    Runs local YOLO26 person detection on raw image bytes.
    Uses onnxruntime when HEADCOUNT_ENGINE='onnx' or ultralytics is unavailable (Render),
    and respects HEADCOUNT_ENGINE='auto' | 'onnx' | 'pt'.
    """
    if ACTIVE_ENGINE == "onnx":
        return count_people_with_onnx(image_bytes)
    return count_people_with_pt(image_bytes)
