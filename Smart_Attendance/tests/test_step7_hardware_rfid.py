import os
import sys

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
from app.main import app, seed_demo_rfid_students
from app.models import (
    AttendanceRecord,
    AttendanceSession,
    Class,
    RoleEnum,
    SessionStatus,
    Student,
    Subject,
    Teacher,
    User,
)
from app.services.security import create_access_token, hash_password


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


@pytest.fixture(scope="module", autouse=True)
def setup_database():
    app.dependency_overrides[get_db] = override_get_db
    Base.metadata.create_all(bind=test_engine)
    db = TestingSessionLocal()

    cls = Class(name="CSE A", department="CSE", semester=3, section="A")
    subj = Subject(code="1BCSEL306", name="Embedded IoT Laboratory", department="CSE", semester=3)
    db.add_all([cls, subj])
    db.flush()

    u_teacher = User(
        username="vv77",
        email="vv77@faculty.vvce.internal",
        hashed_password=hash_password("Teacher@123"),
        role=RoleEnum.TEACHER,
        is_active=True,
    )
    db.add(u_teacher)
    db.flush()

    teacher = Teacher(
        user_id=u_teacher.id,
        employee_id="vv77",
        name="Prof. RFID Tester",
        department="CSE",
    )
    db.add(teacher)
    db.flush()

    u_stu = User(
        username="csea_08",
        email="csea_08@vvce.ac.in",
        hashed_password=hash_password("student"),
        role=RoleEnum.STUDENT,
        is_active=True,
    )
    db.add(u_stu)
    db.flush()

    # Pre-existing CSE A student without RFID UID yet (matches real DB state)
    student = Student(
        user_id=u_stu.id,
        roll_no="CSEA-08",
        student_id="UNMAPPED-CSEA-08",
        usn="4VV25CS008",
        rfid_uid=None,
        name="Mr. ABHIVISHNU N",
        department="CSE",
        semester=3,
        section="A",
        class_id=cls.id,
    )
    db.add(student)
    db.commit()

    # Run startup seed twice to verify idempotency and zero duplicates
    seed_demo_rfid_students(db)
    seed_demo_rfid_students(db)
    db.close()

    yield

    Base.metadata.drop_all(bind=test_engine)
    app.dependency_overrides.pop(get_db, None)


def _teacher_headers():
    db = TestingSessionLocal()
    user = db.query(User).filter(User.username == "vv77").first()
    db.close()
    token = create_access_token({"sub": user.username, "role": "TEACHER", "user_id": user.id})
    return {"Authorization": f"Bearer {token}"}


def test_teacher_gated_hardware_rfid_flow_and_all_attendance():
    headers = _teacher_headers()

    # 1. Before session starts: hardware status is inactive and scan is strictly blocked
    st0 = client.get("/api/hardware/status")
    assert st0.status_code == 200
    assert st0.json() == {"session_active": False, "session_id": None, "subject": None}

    blocked = client.post("/api/hardware/rfid-scan", json={"rfid_uid": " 144b69e7 "})
    assert blocked.status_code == 200
    assert blocked.json() == {"status": "NO_SESSION", "student_name": "", "message": "Session Inactive"}

    db = TestingSessionLocal()
    assert db.query(AttendanceRecord).count() == 0
    cls = db.query(Class).filter(Class.name == "CSE A").first()
    subj = db.query(Subject).filter(Subject.code == "1BCSEL306").first()
    cls_id, subj_id = cls.id, subj.id
    db.close()

    # 2. Teacher starts session -> hardware status shows active
    r_start = client.post(
        "/sessions/start",
        json={"class_id": cls_id, "subject_id": subj_id, "room_no": "IoT-Lab"},
        headers=headers,
    )
    assert r_start.status_code == 200
    sid = r_start.json()["session"]["id"]

    st1 = client.get("/api/hardware/status")
    assert st1.status_code == 200
    assert st1.json() == {
        "session_active": True,
        "session_id": sid,
        "subject": "Embedded IoT Laboratory",
    }

    # 3. Unknown UID returns UNKNOWN without writing record
    unk = client.post("/api/hardware/rfid-scan", json={"rfid_uid": "DEADBEEF"})
    assert unk.status_code == 200
    assert unk.json() == {"status": "UNKNOWN", "student_name": "", "message": "Unknown Card"}

    # 4. Valid registered RFID UIDs (144B69E7 -> AbhiVishnu N, 109DFB5C -> B G chandrashekar)
    ok_vishnu = client.post("/api/hardware/rfid-scan", json={"rfid_uid": " 14 4b 69 e7 "})
    assert ok_vishnu.status_code == 200
    assert ok_vishnu.json() == {
        "status": "OK",
        "student_name": "AbhiVishnu N",
        "message": "Present",
    }

    ok_chandru = client.post("/api/hardware/rfid-scan", json={"rfid_uid": "109DFB5C"})
    assert ok_chandru.status_code == 200
    assert ok_chandru.json() == {
        "status": "OK",
        "student_name": "B G chandrashekar",
        "message": "Present",
    }

    # 5. Re-scanning same cards returns DUPLICATE
    dup = client.post("/api/hardware/rfid-scan", json={"rfid_uid": "144B69E7"})
    assert dup.status_code == 200
    assert dup.json() == {
        "status": "DUPLICATE",
        "student_name": "AbhiVishnu N",
        "message": "Already Scanned",
    }

    # Dashboard scanned_id_count & session attendance & all-attendance include complete fields
    dash = client.get("/api/dashboard/summary", headers=headers)
    assert dash.status_code == 200
    assert dash.json()["scanned_id_count"] == 2

    sess_att = client.get(f"/sessions/{sid}/attendance", headers=headers)
    assert sess_att.status_code == 200
    records_by_uid = {r["rfid_uid"]: r for r in sess_att.json()["records"]}
    assert set(records_by_uid.keys()) == {"144B69E7", "109DFB5C"}
    assert records_by_uid["144B69E7"]["name"] == "AbhiVishnu N"
    assert records_by_uid["144B69E7"]["usn"] == "4VV25CS008"
    assert records_by_uid["144B69E7"]["subject_name"] == "Embedded IoT Laboratory"
    assert records_by_uid["144B69E7"]["method_label"] == "RFID"
    assert records_by_uid["109DFB5C"]["name"] == "B G chandrashekar"
    assert records_by_uid["109DFB5C"]["method_label"] == "RFID"

    all_att = client.get("/attendance/all?search=144B69E7", headers=headers)
    assert all_att.status_code == 200
    assert all_att.json()["total_records"] == 1
    assert all_att.json()["records"][0]["session_id"] == sid

    # 6. End session -> hardware status inactive and scans blocked again while history remains visible
    end_res = client.post(f"/sessions/{sid}/end", headers=headers)
    assert end_res.status_code == 200

    blocked_after = client.post("/api/hardware/rfid-scan", json={"rfid_uid": "144B69E7"})
    assert blocked_after.status_code == 200
    assert blocked_after.json() == {"status": "NO_SESSION", "student_name": "", "message": "Session Inactive"}

    hist = client.get("/attendance/all", headers=headers)
    assert hist.status_code == 200
    assert hist.json()["total_records"] == 2
