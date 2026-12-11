import os
import sys
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure backend is in path
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.abspath(os.path.join(current_dir, "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.database.session import Base, get_db
from app.main import app
from app.models import (
    User, Teacher, Student, Class, Subject,
    RoleEnum, SessionStatus, AttendanceStatus, ScanMethod, VerificationStatus
)
from app.services.security import hash_password, create_access_token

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

    # Create Class & Subject
    c = Class(name="CSE-6A", department="CSE", semester=6, section="A")
    s = Subject(code="CS601", name="IoT and Smart Systems", department="CSE", semester=6)
    db.add_all([c, s])
    db.flush()

    # Create Teacher
    u_teacher = User(
        username="tch-001",
        email="alan@university.edu",
        hashed_password=hash_password("Teacher@123"),
        role=RoleEnum.TEACHER,
        is_active=True
    )
    db.add(u_teacher)
    db.flush()

    t = Teacher(
        user_id=u_teacher.id,
        employee_id="tch-001",
        name="Dr. Alan Turing",
        department="CSE"
    )

    # Create Student
    u_student = User(
        username="21cs001",
        email="alice@university.edu",
        hashed_password=hash_password("Student@123"),
        role=RoleEnum.STUDENT,
        is_active=True
    )
    db.add(u_student)
    db.flush()

    st = Student(
        user_id=u_student.id,
        roll_no="21cs001",
        student_id="STU-RFID-1001",
        name="Alice Smith",
        department="CSE",
        semester=6,
        section="A",
        class_id=c.id
    )

    db.add_all([t, st])
    db.commit()
    db.close()

    yield

    Base.metadata.drop_all(bind=test_engine)
    app.dependency_overrides.pop(get_db, None)

def get_teacher_token():
    return create_access_token({"sub": "tch-001", "role": "TEACHER", "user_id": 1})

def get_student_token():
    return create_access_token({"sub": "21cs001", "role": "STUDENT", "user_id": 2})

def test_teacher_profile_and_metadata():
    token = get_teacher_token()
    headers = {"Authorization": f"Bearer {token}"}

    # Profile
    r_prof = client.get("/teacher/profile", headers=headers)
    assert r_prof.status_code == 200
    assert r_prof.json()["employee_id"] == "tch-001"

    # Classes
    r_cls = client.get("/teacher/classes", headers=headers)
    assert r_cls.status_code == 200
    assert len(r_cls.json()) >= 1
    assert r_cls.json()[0]["name"] == "CSE-6A"

    # Subjects
    r_sub = client.get("/teacher/subjects", headers=headers)
    assert r_sub.status_code == 200
    assert len(r_sub.json()) >= 1
    assert r_sub.json()[0]["code"] == "CS601"

def test_session_lifecycle_and_scan():
    t_token = get_teacher_token()
    headers = {"Authorization": f"Bearer {t_token}"}

    # 1. Start Session
    r_start = client.post("/sessions/start", json={
        "class_id": 1,
        "subject_id": 1,
        "room_no": "IoT-Lab-1"
    }, headers=headers)
    assert r_start.status_code == 200
    session_id = r_start.json()["session_id"]
    assert session_id is not None

    # 2. Get Active Session
    r_active = client.get("/sessions/active", headers=headers)
    assert r_active.status_code == 200
    assert r_active.json()["active"] is True
    assert r_active.json()["session"]["id"] == session_id

    # 3. Scan Student RFID
    r_scan = client.post("/scan", json={
        "student_id": "STU-RFID-1001",
        "session_id": session_id
    }, headers=headers)
    assert r_scan.status_code == 200
    assert r_scan.json()["status"] == "SUCCESS"
    rec_id = r_scan.json()["record"]["record_id"]

    # 4. Duplicate scan rejected
    r_dup = client.post("/scan", json={
        "student_id": "STU-RFID-1001",
        "session_id": session_id
    }, headers=headers)
    assert r_dup.status_code == 409

    # 5. Teacher badge scanned should not mark attendance as student
    r_tscan = client.post("/scan", json={
        "student_id": "tch-001",
        "session_id": session_id
    }, headers=headers)
    assert r_tscan.status_code == 200
    assert r_tscan.json()["status"] == "TEACHER_DETECTED"

    # 6. Manual attendance correction (requires reason)
    r_corr_fail = client.post("/attendance/correct", json={
        "record_id": rec_id,
        "new_status": "LATE",
        "reason": ""
    }, headers=headers)
    assert r_corr_fail.status_code == 422

    r_corr = client.post("/attendance/correct", json={
        "record_id": rec_id,
        "new_status": "LATE",
        "reason": "Traffic delay approved by HOD"
    }, headers=headers)
    assert r_corr.status_code == 200
    assert r_corr.json()["new_status"] == "LATE"

    # 7. Check session attendance roster
    r_att = client.get(f"/sessions/{session_id}/attendance", headers=headers)
    assert r_att.status_code == 200
    records = r_att.json()["records"]
    assert len(records) == 1
    assert records[0]["status"] == "LATE"

    # 8. End session
    r_end = client.post(f"/sessions/{session_id}/end", headers=headers)
    assert r_end.status_code == 200

    # Active session is now None
    r_active2 = client.get("/sessions/active", headers=headers)
    assert r_active2.status_code == 200
    assert r_active2.json()["active"] is False

def test_reports_copy_and_csv():
    t_token = get_teacher_token()
    headers = {"Authorization": f"Bearer {t_token}"}

    # Start session
    r_start = client.post("/sessions/start", json={"class_id": 1, "subject_id": 1}, headers=headers)
    sid = r_start.json()["session_id"]
    client.post("/scan", json={"student_id": "STU-RFID-1001", "session_id": sid}, headers=headers)

    # Copy report
    r_copy = client.get(f"/reports/copy?session_id={sid}", headers=headers)
    assert r_copy.status_code == 200
    assert "Alice Smith" in r_copy.json()["report_text"]

    # CSV report
    r_csv = client.get(f"/reports/csv?session_id={sid}", headers=headers)
    assert r_csv.status_code == 200
    assert "Alice Smith" in r_csv.text


def test_session_roster_and_bulk_manual_attendance():
    t_token = get_teacher_token()
    headers = {"Authorization": f"Bearer {t_token}"}

    # Add a second class with no students and verify nullable usn/rfid_uid on existing student
    db = TestingSessionLocal()
    try:
        stu1 = db.query(Student).filter(Student.roll_no == "21cs001").first()
        assert stu1 is not None
        assert stu1.usn is None
        assert stu1.rfid_uid is None

        u2 = User(
            username="21cs002",
            email="bob@university.edu",
            hashed_password=hash_password("Student@123"),
            role=RoleEnum.STUDENT,
            is_active=True,
        )
        db.add(u2)
        db.flush()
        stu2 = Student(
            user_id=u2.id,
            roll_no="21cs002",
            student_id="UNMAPPED-002",
            name="Bob Kumar",
            department="CSE",
            semester=6,
            section="A",
            class_id=1,
        )
        empty_cls = Class(name="CSE B", department="CSE", semester=3, section="B")
        db.add_all([stu2, empty_cls])
        db.commit()
        empty_cls_id = empty_cls.id
        stu2_id = stu2.id
    finally:
        db.close()

    # Start session for CSE B (no seeded students)
    r_empty_sess = client.post("/sessions/start", json={"class_id": empty_cls_id, "subject_id": 1}, headers=headers)
    assert r_empty_sess.status_code == 200
    empty_sid = r_empty_sess.json()["session_id"]
    r_empty_roster = client.get(f"/sessions/{empty_sid}/roster", headers=headers)
    assert r_empty_roster.status_code == 200
    assert r_empty_roster.json()["total_students"] == 0
    assert r_empty_roster.json()["roster"] == []

    # Start session for class 1 (has Alice Smith + Bob Kumar)
    r_sess = client.post("/sessions/start", json={"class_id": 1, "subject_id": 1}, headers=headers)
    assert r_sess.status_code == 200
    sid = r_sess.json()["session_id"]
    assert r_sess.json()["session"]["class_name"] == "CSE-6A"

    # Hardware scan Alice Smith first
    r_scan = client.post("/scan", json={"student_id": "STU-RFID-1001", "session_id": sid}, headers=headers)
    assert r_scan.status_code == 200

    # Fetch roster: Alice should automatically be PRESENT (HARDWARE), Bob ABSENT (MANUAL)
    r_roster = client.get(f"/sessions/{sid}/roster", headers=headers)
    assert r_roster.status_code == 200
    roster_data = r_roster.json()
    assert roster_data["total_students"] == 2
    by_name = {item["name"]: item for item in roster_data["roster"]}
    assert by_name["Alice Smith"]["status"] == "PRESENT"
    assert by_name["Alice Smith"]["method"] == "sensor"
    assert by_name["Alice Smith"]["is_hardware_scanned"] is True
    assert by_name["Bob Kumar"]["status"] == "ABSENT"

    # Save bulk manual attendance marking Bob PRESENT and preserving Alice
    r_save = client.post(
        f"/sessions/{sid}/manual-attendance",
        json={
            "entries": [
                {"student_id": by_name["Alice Smith"]["student_id"], "status": "PRESENT"},
                {"student_id": stu2_id, "status": "PRESENT"},
            ]
        },
        headers=headers,
    )
    assert r_save.status_code == 200
    assert r_save.json()["present_count"] == 2
    assert r_save.json()["preserved_count"] == 1
    assert r_save.json()["created_count"] == 1

    # Verify attendance table and hardware scan method preserved without double counting
    r_att = client.get(f"/sessions/{sid}/attendance", headers=headers)
    assert r_att.status_code == 200
    assert r_att.json()["total_marked"] == 2
    assert r_att.json()["present_count"] == 2
    att_by_name = {rec["name"]: rec for rec in r_att.json()["records"]}
    assert att_by_name["Alice Smith"]["scan_method"] == "RFID_CARD"
    assert att_by_name["Alice Smith"]["method"] == "sensor"
    assert att_by_name["Bob Kumar"]["scan_method"] == "MANUAL_OVERRIDE"
    assert att_by_name["Bob Kumar"]["method"] == "manual"

    # Separate report summary, copy, and CSV by type (sensor vs manual)
    r_sum = client.get(f"/reports/summary?session_id={sid}", headers=headers)
    assert r_sum.status_code == 200
    sum_data = r_sum.json()
    assert sum_data["sensor"]["total"] == 1
    assert sum_data["manual"]["total"] == 1
    assert sum_data["sensor"]["filename"].startswith("sensor_attendance_CSE-6A_CS601_")
    assert sum_data["manual"]["filename"].startswith("manual_attendance_CSE-6A_CS601_")

    r_copy_sensor = client.get(f"/reports/copy?session_id={sid}&type=sensor", headers=headers)
    assert r_copy_sensor.status_code == 200
    assert "Alice Smith" in r_copy_sensor.json()["report_text"]
    assert "Bob Kumar" not in r_copy_sensor.json()["report_text"]

    r_copy_manual = client.get(f"/reports/copy?session_id={sid}&type=manual", headers=headers)
    assert r_copy_manual.status_code == 200
    assert "Bob Kumar" in r_copy_manual.json()["report_text"]
    assert "Alice Smith" not in r_copy_manual.json()["report_text"]

    r_csv_sensor = client.get(f"/reports/csv?session_id={sid}&type=sensor", headers=headers)
    assert r_csv_sensor.status_code == 200
    assert "Sl. No.,Student Name,USN/Tag ID,Status,Timestamp,Method" in r_csv_sensor.text
    assert "Alice Smith" in r_csv_sensor.text
    assert "Bob Kumar" not in r_csv_sensor.text
    assert "sensor_attendance_" in r_csv_sensor.headers.get("content-disposition", "")

    r_csv_manual = client.get(f"/reports/csv?session_id={sid}&type=manual", headers=headers)
    assert r_csv_manual.status_code == 200
    assert "Sl. No.,Student Name,Status,Timestamp,Method" in r_csv_manual.text
    assert "Bob Kumar" in r_csv_manual.text
    assert "Alice Smith" not in r_csv_manual.text
    assert "manual_attendance_" in r_csv_manual.headers.get("content-disposition", "")


def test_manual_section_attendance():
    t_token = get_teacher_token()
    s_token = get_student_token()
    headers = {"Authorization": f"Bearer {t_token}"}
    s_headers = {"Authorization": f"Bearer {s_token}"}

    payload = {
        "date": "2026-12-09",
        "section": "B",
        "students": [
            {"slNo": 1, "rollNo": "CS-2B-01", "usn": "4EV25CS065", "name": "STUDENT ONE", "status": "PRESENT"},
            {"slNo": 2, "rollNo": "CS-2B-02", "usn": "4EV25CS066", "name": "STUDENT TWO", "status": "ABSENT"},
        ],
    }

    # Student role must be rejected
    r_forbidden = client.post("/attendance/manual-section", json=payload, headers=s_headers)
    assert r_forbidden.status_code == 403

    # Invalid section rejected
    r_bad_sec = client.post("/attendance/manual-section", json={**payload, "section": "Z"}, headers=headers)
    assert r_bad_sec.status_code == 400

    # Valid submission
    r_submit = client.post("/attendance/manual-section", json=payload, headers=headers)
    assert r_submit.status_code == 200
    data = r_submit.json()
    assert data["date"] == "2026-12-09"
    assert data["section"] == "B"
    assert data["total_count"] == 2
    assert data["present_count"] == 1
    assert data["absent_count"] == 1
    assert data["created_count"] == 2

    # Re-submit updates existing records (upsert)
    payload_updated = {
        "date": "2026-12-09",
        "section": "B",
        "students": [
            {"slNo": 1, "rollNo": "CS-2B-01", "usn": "4EV25CS065", "name": "STUDENT ONE", "status": "PRESENT"},
            {"slNo": 2, "rollNo": "CS-2B-02", "usn": "4EV25CS066", "name": "STUDENT TWO", "status": "PRESENT"},
        ],
    }
    r_resubmit = client.post("/attendance/manual-section", json=payload_updated, headers=headers)
    assert r_resubmit.status_code == 200
    assert r_resubmit.json()["present_count"] == 2
    assert r_resubmit.json()["absent_count"] == 0
    assert r_resubmit.json()["updated_count"] == 2

    # Fetch back submitted records
    r_get = client.get("/attendance/manual-section?date=2026-12-09&section=B", headers=headers)
    assert r_get.status_code == 200
    assert r_get.json()["total_count"] == 2
    assert r_get.json()["present_count"] == 2
    assert "report" in data
    assert data["report"]["report_type"] == "manual"
    assert data["report"]["attendance_percentage"] == "50.0"


def test_complete_attendance_auto_report_generation():
    t_token = get_teacher_token()
    headers = {"Authorization": f"Bearer {t_token}"}

    # 1. Start sensor session on Class 1 (has Alice Smith + Bob Kumar), scan only Alice Smith
    r_start = client.post("/sessions/start", json={"class_id": 1, "subject_id": 1, "room_no": "Lab-1"}, headers=headers)
    assert r_start.status_code == 200
    sid = r_start.json()["session_id"]

    r_scan = client.post("/scan", json={"student_id": "STU-RFID-1001", "session_id": sid}, headers=headers)
    assert r_scan.status_code == 200

    # Complete Sensor Attendance -> marks session COMPLETED, finalizes unscanned Bob as ABSENT ('sensor'), generates sensor report
    r_comp_sensor = client.post(f"/sessions/{sid}/complete-sensor", json={}, headers=headers)
    assert r_comp_sensor.status_code == 200
    s_rep = r_comp_sensor.json()["report"]
    assert s_rep["report_type"] == "sensor"
    assert s_rep["session_id"] == sid
    assert s_rep["total_students"] == 2
    assert s_rep["present_count"] == 1
    assert s_rep["absent_count"] == 1
    assert s_rep["attendance_percentage"] == "50.0"
    assert s_rep["filename"].startswith("sensor_attendance_")

    # Subsequent scan must be rejected because session is COMPLETED
    r_late_scan = client.post("/scan", json={"student_id": "21cs002", "session_id": sid}, headers=headers)
    assert r_late_scan.status_code == 400

    # Export Sensor CSV & Copy Sensor Attendance (no manual rows mixed in)
    r_s_csv = client.get(f"/reports/generated/{s_rep['id']}/csv", headers=headers)
    assert r_s_csv.status_code == 200
    assert "Sl. No.,USN/Tag ID,Student Name,Status,Scan Timestamp,Method" in r_s_csv.text
    assert "Alice Smith,PRESENT" in r_s_csv.text
    assert "Bob Kumar,ABSENT" in r_s_csv.text
    assert ",manual" not in r_s_csv.text

    r_s_copy = client.get(f"/reports/generated/{s_rep['id']}/copy", headers=headers)
    assert r_s_copy.status_code == 200
    assert "Automatic / Sensor Attendance Report" in r_s_copy.json()["report_text"]

    # 2. Start a NEW active sensor session & scan Alice, then run Manual Attendance concurrently
    #    Verify Manual Attendance is completely decoupled and leaves the active sensor session & scans intact!
    r_active_sensor = client.post("/sessions/start", json={"class_id": 1, "subject_id": 1, "room_no": "Lab-2"}, headers=headers)
    assert r_active_sensor.status_code == 200
    active_sid = r_active_sensor.json()["session_id"]
    client.post("/scan", json={"student_id": "STU-RFID-1001", "session_id": active_sid}, headers=headers)

    r_comp_manual = client.post(
        "/attendance/manual-section",
        json={
            "date": "2026-12-10",
            "section": "C",
            "subject_id": 1,
            "students": [
                {"slNo": 1, "rollNo": "CS-2C-01", "usn": "4EV25CS101", "name": "C ONE", "status": "PRESENT"},
                {"slNo": 2, "rollNo": "CS-2C-02", "usn": "4EV25CS102", "name": "C TWO", "status": "ABSENT"},
            ],
        },
        headers=headers,
    )
    assert r_comp_manual.status_code == 200
    m_rep = r_comp_manual.json()["report"]
    assert m_rep["report_type"] == "manual"
    assert m_rep["session_id"] is None
    assert m_rep["section"] == "CSE C"
    assert m_rep["present_count"] == 1
    assert m_rep["absent_count"] == 1
    assert m_rep["filename"].startswith("manual_attendance_CSE_C_")

    # Active sensor session must STILL be active with only Alice's sensor record intact
    r_still_active = client.get("/sessions/active", headers=headers)
    assert r_still_active.status_code == 200
    assert r_still_active.json()["active"] is True
    assert r_still_active.json()["session"]["id"] == active_sid
    r_att_check = client.get(f"/sessions/{active_sid}/attendance", headers=headers)
    assert r_att_check.status_code == 200
    assert r_att_check.json()["total_marked"] == 1
    assert r_att_check.json()["records"][0]["scan_method"] == "RFID_CARD"

    r_m_csv = client.get(f"/reports/generated/{m_rep['id']}/csv?type=manual", headers=headers)
    assert r_m_csv.status_code == 200
    assert "Sl. No.,Test Roll,USN,Student Name,Status,Timestamp,Method" in r_m_csv.text
    assert "C ONE,PRESENT" in r_m_csv.text
    assert ",sensor" not in r_m_csv.text

    # List generated reports -> separated sensor_reports and manual_reports newest first
    r_list = client.get("/reports/generated", headers=headers)
    assert r_list.status_code == 200
    assert any(r["id"] == s_rep["id"] for r in r_list.json()["sensor_reports"])
    assert any(r["id"] == m_rep["id"] for r in r_list.json()["manual_reports"])
