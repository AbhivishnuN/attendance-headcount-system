import base64
import os
import sys
from unittest.mock import patch

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.abspath(os.path.join(current_dir, "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.database.session import Base, get_db
from app.main import app
from app.models import (
    User,
    Teacher,
    Student,
    Class,
    Subject,
    AttendanceSession,
    AttendanceRecord,
    RoleEnum,
    SessionStatus,
    AttendanceStatus,
    VerificationStatus,
    ScanMethod,
)
from app.services.security import hash_password, create_access_token
from app.services import headcount_ai
from app.services.headcount_ai import (
    count_people_in_image,
    count_people_with_onnx,
    _postprocess_onnx,
)


test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


def _dummy_jpeg_bytes() -> bytes:
    img = np.zeros((240, 320, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


def _dummy_jpeg_data_url() -> str:
    b64 = base64.b64encode(_dummy_jpeg_bytes()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


@pytest.fixture(scope="module", autouse=True)
def setup_database():
    app.dependency_overrides[get_db] = override_get_db
    Base.metadata.create_all(bind=test_engine)
    db = TestingSessionLocal()

    cls = Class(name="CSE A", department="CSE", semester=3, section="A")
    subj = Subject(code="1BITMA301", name="Mathematics-III", department="CSE", semester=3)
    db.add_all([cls, subj])
    db.flush()

    u_teacher = User(
        username="vv88",
        email="vv88@faculty.vvce.internal",
        hashed_password=hash_password("Teacher@123"),
        role=RoleEnum.TEACHER,
        is_active=True,
    )
    db.add(u_teacher)
    db.flush()

    teacher = Teacher(
        user_id=u_teacher.id,
        employee_id="vv88",
        name="Prof. YOLO Tester",
        department="CSE",
    )
    db.add(teacher)
    db.flush()

    # Create 2 students in CSE A
    for idx in range(1, 3):
        u_stu = User(
            username=f"vvce25cse00{idx}",
            email=f"vvce25cse00{idx}@vvce.ac.in",
            hashed_password=hash_password("student"),
            role=RoleEnum.STUDENT,
            is_active=True,
        )
        db.add(u_stu)
        db.flush()
        db.add(Student(
            user_id=u_stu.id,
            roll_no=f"vvce25cse00{idx}",
            student_id=f"STU-RFID-88{idx}",
            name=f"Student {idx}",
            department="CSE",
            semester=3,
            section="A",
            class_id=cls.id,
        ))

    db.commit()
    db.close()

    yield

    Base.metadata.drop_all(bind=test_engine)
    app.dependency_overrides.pop(get_db, None)


def _teacher_headers():
    db = TestingSessionLocal()
    user = db.query(User).filter(User.username == "vv88").first()
    db.close()
    token = create_access_token({"sub": user.username, "role": "TEACHER", "user_id": user.id})
    return {"Authorization": f"Bearer {token}"}


def test_health_endpoint_lightweight():
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_yolo26_service_lazy_loads_and_counts_people():
    # Lazy-loaded: ONNX session starts as None until first inference request
    assert headcount_ai._ort_session is None
    res = count_people_in_image(_dummy_jpeg_bytes())
    assert isinstance(res["headcount"], int)
    assert res["annotated_image_base64"].startswith("data:image/jpeg;base64,")
    assert "avg_confidence" in res
    assert "notes" in res

    # Verify standalone ONNX engine loads lazily on first call and caches session
    onnx_res = count_people_with_onnx(_dummy_jpeg_bytes())
    cached_session = headcount_ai._ort_session
    assert cached_session is not None
    assert isinstance(onnx_res["headcount"], int)
    assert onnx_res["annotated_image_base64"].startswith("data:image/jpeg;base64,")
    assert "onnxruntime" in onnx_res["notes"]
    count_people_with_onnx(_dummy_jpeg_bytes())
    assert headcount_ai._ort_session is cached_session

    # Verify (1, N, 6) NMS-free layout postprocessing filters class 0 & conf >= 0.30
    nms_free = np.array([[[10.0, 20.0, 100.0, 200.0, 0.85, 0.0], [10.0, 20.0, 50.0, 60.0, 0.90, 2.0]]], dtype=np.float32)
    boxes_6, scores_6 = _postprocess_onnx([nms_free], (480, 640), 1.0, (0, 0))
    assert len(boxes_6) == 1
    assert scores_6[0] == pytest.approx(0.85, abs=1e-4)

    # Verify (1, 84, N) raw layout postprocessing filters class 0 & conf >= 0.35
    raw_84 = np.zeros((1, 84, 2), dtype=np.float32)
    raw_84[0, :4, 0] = [100.0, 120.0, 50.0, 140.0]
    raw_84[0, 4, 0] = 0.78  # class 0 (person)
    raw_84[0, :4, 1] = [200.0, 200.0, 40.0, 40.0]
    raw_84[0, 6, 1] = 0.92  # class 2 (car)
    boxes_84, scores_84 = _postprocess_onnx([raw_84], (480, 640), 1.0, (0, 0))
    assert len(boxes_84) == 1
    assert scores_84[0] == pytest.approx(0.78, abs=1e-4)


def test_anti_phone_photo_spoof_filtering():
    # 1. Screen-exclusion rule: person inside cell phone (overlap >= 0.50, area <= 1.2x screen)
    # Real holder (large box: 300x400 = 120,000), phone (120x180 = 21,600), spoof person on screen (100x160 = 16,000)
    raw_84 = np.zeros((1, 84, 4), dtype=np.float32)
    # Anchor 0: Real holder centered at (480, 240), size (200x400) -> x=[380..580], y=[40..440]
    raw_84[0, :4, 0] = [480.0, 240.0, 200.0, 400.0]
    raw_84[0, 4, 0] = 0.88  # class 0 (person >= 0.35)
    # Anchor 1: Phone screen at (160, 240), size (120x180) -> x=[100..220], y=[150..330]
    raw_84[0, :4, 1] = [160.0, 240.0, 120.0, 180.0]
    raw_84[0, 4 + 67, 1] = 0.30  # class 67 (cell phone >= 0.25)
    # Anchor 2: Photo person inside phone at (160, 240), size (100x160) -> x=[110..210], y=[160..320]
    raw_84[0, :4, 2] = [160.0, 240.0, 100.0, 160.0]
    raw_84[0, 4, 2] = 0.72  # class 0 (person >= 0.35)
    # Anchor 3: Nested held-photo person strictly inside Real holder (<=20% area, >=85% overlap)
    # Holder area = 80,000; nested photo size (60x100 = 6,000 <= 16,000) at (480, 240)
    raw_84[0, :4, 3] = [480.0, 240.0, 60.0, 100.0]
    raw_84[0, 4, 3] = 0.65  # class 0 (person >= 0.35)

    p_boxes, p_scores, s_boxes = headcount_ai._extract_onnx_detections([raw_84], (640, 640), 1.0, (0, 0))
    assert len(p_boxes) == 3
    assert len(s_boxes) == 1

    valid_boxes, valid_scores, rejected = headcount_ai._filter_spoof_detections(p_boxes, p_scores, s_boxes)
    assert len(valid_boxes) == 1
    assert valid_scores[0] == pytest.approx(0.88, abs=1e-4)
    assert sorted(r[1] for r in rejected) == ["spoof_nested", "spoof_screen"]

    # Check annotation + ignored_spoofs output
    frame = np.zeros((640, 640, 3), dtype=np.uint8)
    out = headcount_ai._annotate_and_encode(frame, valid_boxes, valid_scores, "test-onnx", rejected=rejected)
    assert out["headcount"] == 1
    assert out["ignored_spoofs"] == 2
    assert "ignored_spoofs=2" in out["notes"]
    assert out["annotated_image_base64"].startswith("data:image/jpeg;base64,")

    # Verify both PyTorch engine & ONNX engine share identical spoof filtering
    from unittest.mock import MagicMock
    mock_boxes = MagicMock()
    mock_boxes.__len__.return_value = 4
    mock_boxes.xyxy.cpu.return_value.numpy.return_value = np.array([
        [380, 40, 580, 440],
        [100, 150, 220, 330],
        [110, 160, 210, 320],
        [450, 190, 510, 290],
    ], dtype=np.float32)
    mock_boxes.conf.cpu.return_value.numpy.return_value = np.array([0.88, 0.30, 0.72, 0.65], dtype=np.float32)
    mock_boxes.cls.cpu.return_value.numpy.return_value = np.array([0, 67, 0, 0], dtype=np.float32)
    mock_result = MagicMock()
    mock_result.boxes = mock_boxes
    mock_model = MagicMock()
    mock_model.predict.return_value = [mock_result]

    with patch.object(headcount_ai, "_init_pt_model", return_value=mock_model):
        pt_out = headcount_ai.count_people_with_pt(_dummy_jpeg_bytes())
        assert pt_out["headcount"] == 1
        assert pt_out["ignored_spoofs"] == 2
        # Confirm classes=[0, 62, 63, 67] and conf=0.25 were requested from YOLO .pt
        _, kwargs = mock_model.predict.call_args
        assert set(kwargs["classes"]) == {0, 62, 63, 67}
        assert kwargs["conf"] == pytest.approx(0.25)


def test_standalone_headcount_without_active_session():
    headers = _teacher_headers()
    img_url = _dummy_jpeg_data_url()

    with patch(
        "app.routers.camera.count_people_in_image",
        return_value={
            "headcount": 2,
            "annotated_image_base64": img_url,
            "avg_confidence": 0.91,
            "confidence": 0.91,
            "notes": "YOLO detected 2 person(s).",
        },
    ):
        res = client.post(
            "/api/headcount/analyze",
            json={"image_base64": img_url, "session_id": None, "source": "laptop_camera"},
            headers=headers,
        )
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["session_id"] is None
        assert body["headcount"] == 2
        assert body["status"] == "STANDALONE_TEST"
        assert body["verdict_title"] == "Camera Test Complete"
        assert body["report_ready"] is False


def test_headcount_comparison_verdicts_dashboard_and_csv_download():
    headers = _teacher_headers()
    img_url = _dummy_jpeg_data_url()

    db = TestingSessionLocal()
    teacher = db.query(Teacher).filter(Teacher.employee_id == "vv88").first()
    cls = db.query(Class).filter(Class.name == "CSE A").first()
    subj = db.query(Subject).filter(Subject.code == "1BITMA301").first()
    students = db.query(Student).filter(Student.class_id == cls.id).order_by(Student.id.asc()).all()

    session = AttendanceSession(
        teacher_id=teacher.id,
        class_id=cls.id,
        subject_id=subj.id,
        status=SessionStatus.ACTIVE,
        room_no="Lab-1",
    )
    db.add(session)
    db.flush()

    # Mark 2 students present via RFID
    for stu in students:
        db.add(AttendanceRecord(
            session_id=session.id,
            student_id=stu.id,
            status=AttendanceStatus.PRESENT,
            verification_status=VerificationStatus.VERIFIED,
            scan_method=ScanMethod.RFID_CARD,
        ))
    db.commit()
    sid = session.id
    db.close()

    # Case 1: PROXY_ALERT (2 scanned, 1 detected)
    with patch(
        "app.routers.camera.count_people_in_image",
        return_value={
            "headcount": 1,
            "annotated_image_base64": img_url,
            "avg_confidence": 0.85,
            "confidence": 0.85,
            "notes": "YOLO detected 1 person(s).",
        },
    ):
        r_proxy = client.post(
            "/api/headcount/analyze",
            json={"image_base64": img_url, "source": "laptop_camera"},
            headers=headers,
        )
        assert r_proxy.status_code == 200
        b_proxy = r_proxy.json()
        assert b_proxy["session_id"] == sid
        assert b_proxy["status"] == "PROXY_ALERT"
        assert b_proxy["verdict_title"] == "Proxy Alert Detected"
        assert b_proxy["scanned_id_count"] == 2
        assert b_proxy["report_ready"] is False

    # Case 2: UNSCANNED_STUDENTS (2 scanned, 3 detected)
    with patch(
        "app.routers.camera.count_people_in_image",
        return_value={
            "headcount": 3,
            "annotated_image_base64": img_url,
            "avg_confidence": 0.88,
            "confidence": 0.88,
            "notes": "YOLO detected 3 person(s).",
        },
    ):
        r_unscanned = client.post(
            "/api/headcount/analyze",
            json={"image_base64": img_url, "session_id": sid, "source": "laptop_camera"},
            headers=headers,
        )
        assert r_unscanned.status_code == 200
        b_un = r_unscanned.json()
        assert b_un["status"] == "UNSCANNED_STUDENTS"
        assert b_un["verdict_title"] == "Unscanned Students Detected"
        assert b_un["report_ready"] is False

    # Case 3: MATCH (2 scanned, 2 detected)
    with patch(
        "app.routers.camera.count_people_in_image",
        return_value={
            "headcount": 2,
            "annotated_image_base64": img_url,
            "avg_confidence": 0.92,
            "confidence": 0.92,
            "notes": "YOLO detected 2 person(s).",
        },
    ):
        r_match = client.post(
            "/api/headcount/analyze",
            json={"image_base64": img_url, "session_id": sid, "source": "laptop_camera"},
            headers=headers,
        )
        assert r_match.status_code == 200
        b_match = r_match.json()
        assert b_match["status"] == "MATCH"
        assert b_match["verdict_title"] == "No Proxy Detected"
        assert b_match["report_ready"] is True

    # Dashboard summary reflects latest verified MATCH
    r_dash = client.get("/api/dashboard/summary", headers=headers)
    assert r_dash.status_code == 200
    d_body = r_dash.json()
    assert d_body["session_id"] == sid
    assert d_body["latest_headcount"] == 2
    assert d_body["scanned_id_count"] == 2
    assert d_body["verification_status"] == "MATCH"
    assert d_body["verdict_title"] == "No Proxy Detected"
    assert d_body["report_ready"] is True
    assert "annotated_image_base64" not in d_body

    # Verification logs endpoint works cleanly
    r_logs = client.get("/verification/logs", headers=headers)
    assert r_logs.status_code == 200
    assert len(r_logs.json()) >= 3

    # CSV download works immediately for verified session
    r_csv = client.get(f"/api/reports/session/{sid}/download", headers=headers)
    assert r_csv.status_code == 200
    assert "text/csv" in r_csv.headers["content-type"]
    assert "Student 1" in r_csv.text
    assert "MATCH" in r_csv.text
