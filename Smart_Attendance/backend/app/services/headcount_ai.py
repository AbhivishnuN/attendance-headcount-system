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
SCREEN_CLASS_IDS = (62, 63, 67)  # COCO: tv=62, laptop=63, cell phone=67
PERSON_CONF_THRESH = 0.35
SCREEN_CONF_THRESH = 0.25
DEFAULT_CONF_THRESH = PERSON_CONF_THRESH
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


def _box_area(box: Tuple[int, int, int, int]) -> float:
    x1, y1, x2, y2 = box
    return float(max(0, x2 - x1) * max(0, y2 - y1))


def _intersection_area(b1: Tuple[int, int, int, int], b2: Tuple[int, int, int, int]) -> float:
    ix1 = max(b1[0], b2[0])
    iy1 = max(b1[1], b2[1])
    ix2 = min(b1[2], b2[2])
    iy2 = min(b1[3], b2[3])
    return float(max(0, ix2 - ix1) * max(0, iy2 - iy1))


def _filter_spoof_detections(
    person_boxes: List[Tuple[int, int, int, int]],
    person_scores: List[float],
    screen_boxes: List[Tuple[int, int, int, int]],
) -> Tuple[List[Tuple[int, int, int, int]], List[float], List[Tuple[Tuple[int, int, int, int], str]]]:
    """
    Applies anti-phone-photo spoof filtering shared by both ONNX and PyTorch engines:
    1. Screen-exclusion (spoof_screen): person overlap with tv/laptop/cell phone >= 0.50
       AND person_area <= 1.2 * screen_area.
    2. Nested held-photo (spoof_nested): smaller person box has >= 0.85 of its area
       inside a larger non-screen person box AND smaller_area <= 0.20 * larger_area.
    Returns (valid_boxes, valid_scores, rejected_list[(box, reason_code)]).
    """
    areas = [_box_area(b) for b in person_boxes]
    rejected_reasons: Dict[int, str] = {}

    # Rule 1: Screen-exclusion check
    for idx, p_box in enumerate(person_boxes):
        p_area = areas[idx]
        if p_area <= 0:
            continue
        for s_box in screen_boxes:
            s_area = _box_area(s_box)
            if s_area <= 0:
                continue
            overlap_ratio = _intersection_area(p_box, s_box) / p_area
            if overlap_ratio >= 0.50 and p_area <= 1.2 * s_area:
                rejected_reasons[idx] = "spoof_screen"
                break

    # Rule 2: Nested held-photo check against larger real person boxes
    for idx, p_box in enumerate(person_boxes):
        if idx in rejected_reasons:
            continue
        p_area = areas[idx]
        if p_area <= 0:
            continue
        for other_idx, l_box in enumerate(person_boxes):
            if other_idx == idx or rejected_reasons.get(other_idx) == "spoof_screen":
                continue
            l_area = areas[other_idx]
            if l_area <= p_area:
                continue
            inside_ratio = _intersection_area(p_box, l_box) / p_area
            if inside_ratio >= 0.85 and p_area <= 0.20 * l_area:
                rejected_reasons[idx] = "spoof_nested"
                break

    valid_boxes: List[Tuple[int, int, int, int]] = []
    valid_scores: List[float] = []
    rejected: List[Tuple[Tuple[int, int, int, int], str]] = []

    for idx, (box, score) in enumerate(zip(person_boxes, person_scores)):
        reason = rejected_reasons.get(idx)
        if reason:
            rejected.append((box, reason))
        else:
            valid_boxes.append(box)
            valid_scores.append(score)

    return valid_boxes, valid_scores, rejected


def _extract_onnx_detections(
    outputs: List[np.ndarray],
    orig_shape: Tuple[int, int],
    ratio: float,
    pad: Tuple[int, int],
    person_conf_thresh: float = PERSON_CONF_THRESH,
    screen_conf_thresh: float = SCREEN_CONF_THRESH,
    iou_thresh: float = DEFAULT_IOU_THRESH,
) -> Tuple[List[Tuple[int, int, int, int]], List[float], List[Tuple[int, int, int, int]]]:
    """
    Extracts person (class 0 at conf >= 0.35) and screen classes (tv=62, laptop=63,
    cell phone=67 at conf >= 0.25) from either raw (1, 84, N) or NMS-free (1, N, 6) ONNX outputs.
    """
    orig_h, orig_w = orig_shape
    pad_left, pad_top = pad

    pred = np.asarray(outputs[0])
    if pred.ndim == 3:
        pred = pred[0]

    person_boxes: List[Tuple[int, int, int, int]] = []
    person_scores: List[float] = []
    screen_boxes: List[Tuple[int, int, int, int]] = []

    if pred.ndim != 2 or pred.size == 0:
        return person_boxes, person_scores, screen_boxes

    # Case 1: End-to-end NMS-free format (N, 6) -> [x1, y1, x2, y2, score, class_id]
    if pred.shape[1] == 6:
        for row in pred:
            score = float(row[4])
            cls_id = int(round(float(row[5])))
            if cls_id == PERSON_CLASS_ID and score >= person_conf_thresh:
                is_person = True
            elif cls_id in SCREEN_CLASS_IDS and score >= screen_conf_thresh:
                is_person = False
            else:
                continue

            x1 = int(np.clip((float(row[0]) - pad_left) / ratio, 0, orig_w))
            y1 = int(np.clip((float(row[1]) - pad_top) / ratio, 0, orig_h))
            x2 = int(np.clip((float(row[2]) - pad_left) / ratio, 0, orig_w))
            y2 = int(np.clip((float(row[3]) - pad_top) / ratio, 0, orig_h))
            if x2 > x1 and y2 > y1:
                if is_person:
                    person_boxes.append((x1, y1, x2, y2))
                    person_scores.append(score)
                else:
                    screen_boxes.append((x1, y1, x2, y2))
        return person_boxes, person_scores, screen_boxes

    # Case 2: Raw YOLO layout (84, 8400) -> transpose to (8400, 84)
    if pred.shape[0] in (84, 85) and pred.shape[1] not in (84, 85):
        pred = pred.T
    elif pred.shape[0] < pred.shape[1] and pred.shape[0] not in (6,):
        pred = pred.T

    if pred.shape[1] < 5:
        return person_boxes, person_scores, screen_boxes

    cls_scores = pred[:, 4:]
    best_cls = np.argmax(cls_scores, axis=1)
    best_scores = np.max(cls_scores, axis=1)

    def _nms_class(cls_id: int, thresh: float) -> Tuple[List[Tuple[int, int, int, int]], List[float]]:
        if cls_id >= cls_scores.shape[1]:
            return [], []
        mask = (best_cls == cls_id) & (best_scores >= thresh)
        filtered = pred[mask]
        scores = best_scores[mask]
        if filtered.shape[0] == 0:
            return [], []

        cx, cy, bw, bh = filtered[:, 0], filtered[:, 1], filtered[:, 2], filtered[:, 3]
        nms_boxes = np.stack([cx - bw / 2.0, cy - bh / 2.0, bw, bh], axis=1).tolist()
        nms_scores = scores.astype(float).tolist()
        indices = cv2.dnn.NMSBoxes(nms_boxes, nms_scores, thresh, iou_thresh)
        if len(indices) == 0:
            return [], []

        out_boxes: List[Tuple[int, int, int, int]] = []
        out_scores: List[float] = []
        for idx in np.asarray(indices).reshape(-1).tolist():
            bx, by, w_box, h_box = nms_boxes[idx]
            x1 = int(np.clip((bx - pad_left) / ratio, 0, orig_w))
            y1 = int(np.clip((by - pad_top) / ratio, 0, orig_h))
            x2 = int(np.clip((bx + w_box - pad_left) / ratio, 0, orig_w))
            y2 = int(np.clip((by + h_box - pad_top) / ratio, 0, orig_h))
            if x2 > x1 and y2 > y1:
                out_boxes.append((x1, y1, x2, y2))
                out_scores.append(float(nms_scores[idx]))
        return out_boxes, out_scores

    person_boxes, person_scores = _nms_class(PERSON_CLASS_ID, person_conf_thresh)
    for scr_cls in SCREEN_CLASS_IDS:
        sb, _ = _nms_class(scr_cls, screen_conf_thresh)
        screen_boxes.extend(sb)

    return person_boxes, person_scores, screen_boxes


def _postprocess_onnx(
    outputs: List[np.ndarray],
    orig_shape: Tuple[int, int],
    ratio: float,
    pad: Tuple[int, int],
    conf_thresh: float = PERSON_CONF_THRESH,
    iou_thresh: float = DEFAULT_IOU_THRESH,
) -> Tuple[List[Tuple[int, int, int, int]], List[float]]:
    """Backwards-compatible wrapper returning filtered person boxes & scores."""
    person_boxes, person_scores, screen_boxes = _extract_onnx_detections(
        outputs,
        orig_shape,
        ratio,
        pad,
        person_conf_thresh=conf_thresh,
        screen_conf_thresh=SCREEN_CONF_THRESH,
        iou_thresh=iou_thresh,
    )
    valid_boxes, valid_scores, _ = _filter_spoof_detections(person_boxes, person_scores, screen_boxes)
    return valid_boxes, valid_scores


def _annotate_and_encode(
    frame: np.ndarray,
    boxes: List[Tuple[int, int, int, int]],
    scores: List[float],
    engine_label: str,
    rejected: Optional[List[Tuple[Tuple[int, int, int, int], str]]] = None,
) -> Dict:
    """
    Draws valid real people in green ('Person'), rejected spoofs in red
    ('Ignored: Screen' or 'Ignored: Photo'), and headcount banner onto JPEG base64.
    """
    annotated = frame.copy()
    rejected = rejected or []

    # Draw rejected spoofs first (red) so real green boxes stay clearly visible
    for (x1, y1, x2, y2), reason in rejected:
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 0, 239), 2)
        tag = "Ignored: Screen" if reason == "spoof_screen" else "Ignored: Photo"
        (tw, th), _ = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        ty = max(y1 - 6, th + 6)
        cv2.rectangle(annotated, (x1, ty - th - 4), (x1 + tw + 6, ty + 2), (0, 0, 239), -1)
        cv2.putText(
            annotated, tag, (x1 + 3, ty - 2),
            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA,
        )

    # Draw valid real people (green)
    for (x1, y1, x2, y2), score in zip(boxes, scores):
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (34, 197, 94), 2)
        tag = f"Person {score:.2f}"
        (tw, th), _ = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        ty = max(y1 - 6, th + 6)
        cv2.rectangle(annotated, (x1, ty - th - 4), (x1 + tw + 6, ty + 2), (34, 197, 94), -1)
        cv2.putText(
            annotated, tag, (x1 + 3, ty - 2),
            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (15, 23, 42), 1, cv2.LINE_AA,
        )

    headcount = len(boxes)
    ignored_spoofs = len(rejected)
    avg_confidence = round(float(sum(scores) / headcount), 4) if headcount > 0 else 0.0

    banner = f"AI Headcount: {headcount}" + (f" | Ignored: {ignored_spoofs}" if ignored_spoofs > 0 else "")
    font = cv2.FONT_HERSHEY_SIMPLEX
    (btw, bth), _ = cv2.getTextSize(banner, font, 0.72, 2)
    cv2.rectangle(annotated, (12, 12), (24 + btw, 28 + bth), (15, 23, 42), -1)
    cv2.putText(annotated, banner, (18, 20 + bth), font, 0.72, (34, 197, 94), 2, cv2.LINE_AA)

    ok, encoded_buf = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if not ok:
        raise ValueError("Failed to encode annotated frame as JPEG.")

    b64_str = base64.b64encode(encoded_buf.tobytes()).decode("ascii")
    spoof_msg = f", ignored {ignored_spoofs} spoof(s)" if ignored_spoofs > 0 else ""
    return {
        "headcount": headcount,
        "ignored_spoofs": ignored_spoofs,
        "annotated_image_base64": f"data:image/jpeg;base64,{b64_str}",
        "avg_confidence": avg_confidence,
        "confidence": avg_confidence,
        "notes": f"YOLO ({engine_label}) detected {headcount} person(s){spoof_msg} (ignored_spoofs={ignored_spoofs}) with conf >= {PERSON_CONF_THRESH:.2f}.",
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
    """Runs YOLO26 inference strictly via onnxruntime with anti-spoof filtering."""
    frame = _decode_frame(image_bytes)
    session = _init_ort_session()
    input_name = session.get_inputs()[0].name
    blob, ratio, pad = _preprocess_onnx(frame)
    outputs = session.run(None, {input_name: blob})
    person_boxes, person_scores, screen_boxes = _extract_onnx_detections(
        outputs, frame.shape[:2], ratio, pad
    )
    valid_boxes, valid_scores, rejected = _filter_spoof_detections(
        person_boxes, person_scores, screen_boxes
    )
    return _annotate_and_encode(
        frame, valid_boxes, valid_scores, f"{Path(ONNX_MODEL_PATH).name} / onnxruntime", rejected=rejected
    )


def count_people_with_pt(image_bytes: bytes) -> Dict:
    """Runs YOLO26 inference via local ultralytics PyTorch model with anti-spoof filtering."""
    frame = _decode_frame(image_bytes)
    model = _init_pt_model()
    target_classes = [PERSON_CLASS_ID, *SCREEN_CLASS_IDS]
    results = model.predict(frame, classes=target_classes, conf=SCREEN_CONF_THRESH, verbose=False)
    result = results[0]
    boxes_obj = result.boxes

    person_boxes: List[Tuple[int, int, int, int]] = []
    person_scores: List[float] = []
    screen_boxes: List[Tuple[int, int, int, int]] = []

    if boxes_obj is not None and len(boxes_obj) > 0:
        xyxy = boxes_obj.xyxy.cpu().numpy()
        confs = boxes_obj.conf.cpu().numpy()
        clss = boxes_obj.cls.cpu().numpy()
        for row, sc, cid in zip(xyxy, confs, clss):
            cls_id = int(round(float(cid)))
            score = float(sc)
            box = (int(row[0]), int(row[1]), int(row[2]), int(row[3]))
            if cls_id == PERSON_CLASS_ID and score >= PERSON_CONF_THRESH:
                person_boxes.append(box)
                person_scores.append(score)
            elif cls_id in SCREEN_CLASS_IDS and score >= SCREEN_CONF_THRESH:
                screen_boxes.append(box)

    valid_boxes, valid_scores, rejected = _filter_spoof_detections(
        person_boxes, person_scores, screen_boxes
    )
    return _annotate_and_encode(
        frame, valid_boxes, valid_scores, f"{Path(PT_MODEL_PATH).name} / ultralytics", rejected=rejected
    )


def count_people_in_image(image_bytes: bytes) -> Dict:
    """
    Runs local YOLO26 person detection on raw image bytes.
    Uses onnxruntime when HEADCOUNT_ENGINE='onnx' or ultralytics is unavailable (Render),
    and respects HEADCOUNT_ENGINE='auto' | 'onnx' | 'pt'.
    """
    if ACTIVE_ENGINE == "onnx":
        return count_people_with_onnx(image_bytes)
    return count_people_with_pt(image_bytes)
