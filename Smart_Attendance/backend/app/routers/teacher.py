import csv
import io
import json
import re
from datetime import datetime, timezone
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, status, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models import (
    Teacher,
    Student,
    User,
    Class,
    Subject,
    AttendanceSession,
    AttendanceRecord,
    TeacherSessionRecord,
    HeadcountRecord,
    HeadcountTimerSetting,
    VerificationLog,
    AttendanceCorrection,
    AttendanceIssueRequest,
    ManualSectionAttendance,
    GeneratedReport,
    ManualAttendanceReport,
    SessionStatus,
    AttendanceStatus,
    VerificationStatus,
    ScanMethod,
    DiscrepancyType,
    DiscrepancySeverity,
    ReviewStatus,
    CameraType,
)
from app.services.auth_dependencies import get_current_teacher

router = APIRouter(tags=["Teacher Operations (Role Protected)"])


# -------------------------------------------------------------
# Request Schemas
# -------------------------------------------------------------
class StartSessionRequest(BaseModel):
    class_id: int
    subject_id: int
    room_no: Optional[str] = "Lab-IoT-1"


class ScanRequest(BaseModel):
    student_id: str  # RFID card UID or student ID scanned by STM32 or simulator
    session_id: Optional[int] = None


class AttendanceCorrectionRequest(BaseModel):
    record_id: int
    new_status: str  # "PRESENT", "ABSENT", "LATE"
    reason: str      # Mandatory explanation


class TimerSettingUpdateRequest(BaseModel):
    interval_minutes: int
    is_enabled: bool
    camera_source: str
    camera_type: str = "WEBCAM"
    rtsp_username: Optional[str] = None
    rtsp_password: Optional[str] = None


class VerificationReviewRequest(BaseModel):
    log_id: int
    review_status: str  # "RESOLVED_VALID", "RESOLVED_PROXY_CONFIRMED", "RESOLVED_HARDWARE_GLITCH"
    reviewer_notes: str


class IssueResolveRequest(BaseModel):
    issue_id: int
    new_status: str   # "APPROVED", "REJECTED", "UNDER_REVIEW"
    teacher_remarks: str


class ManualAttendanceEntry(BaseModel):
    student_id: int
    status: str  # "PRESENT", "ABSENT", "LATE"


class BulkManualAttendanceRequest(BaseModel):
    entries: List[ManualAttendanceEntry]
    reason: Optional[str] = "Manual attendance roll call"


class SectionManualAttendanceStudent(BaseModel):
    slNo: int
    rollNo: str
    usn: str
    name: str
    status: str = "PRESENT"


class SectionManualAttendanceRequest(BaseModel):
    date: str
    section: str
    session_id: Optional[int] = None
    subject_id: Optional[int] = None
    subject_name: Optional[str] = None
    complete_session: bool = True
    students: List[SectionManualAttendanceStudent]


class CompleteSensorRequest(BaseModel):
    roster: Optional[List[dict]] = None


def _serialize_generated_report(rep: GeneratedReport) -> dict:
    try:
        rows = json.loads(rep.rows_json) if rep.rows_json else []
    except Exception:
        rows = []
    return {
        "id": rep.id,
        "report_key": f"sensor-{rep.id}",
        "session_id": rep.session_id,
        "report_type": rep.report_type,
        "section": rep.section,
        "subject": rep.subject or "",
        "date": rep.date,
        "total_students": rep.total_students,
        "present_count": rep.present_count,
        "absent_count": rep.absent_count,
        "ai_headcount": rep.ai_headcount,
        "attendance_percentage": rep.attendance_percentage,
        "filename": rep.filename,
        "rows": rows,
        "created_at": rep.created_at.isoformat() if rep.created_at else None,
    }


def _serialize_manual_report(rep: ManualAttendanceReport) -> dict:
    try:
        rows = json.loads(rep.rows_json) if rep.rows_json else []
    except Exception:
        rows = []
    return {
        "id": rep.id,
        "report_key": f"manual-{rep.id}",
        "session_id": None,
        "report_type": "manual",
        "section": rep.section,
        "subject": rep.subject or "",
        "date": rep.date,
        "total_students": rep.total_students,
        "present_count": rep.present_count,
        "absent_count": rep.absent_count,
        "ai_headcount": None,
        "attendance_percentage": rep.attendance_percentage,
        "filename": rep.filename,
        "rows": rows,
        "created_at": rep.created_at.isoformat() if rep.created_at else None,
    }


def _normalize_method(scan_method: Optional[ScanMethod]) -> str:
    """Normalize backend ScanMethod enum to clean capture source ('sensor' or 'manual')."""
    if scan_method in (ScanMethod.RFID_CARD, ScanMethod.STM32_SERIAL):
        return "sensor"
    return "manual"


def _sanitize_filename_part(value: Optional[str], fallback: str = "item") -> str:
    raw = (value or "").strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("_")
    return cleaned or fallback


def _build_report_filename(session: AttendanceSession, report_type: Optional[str]) -> str:
    section_part = _sanitize_filename_part(session.class_obj.name if session.class_obj else None, "Class")
    subject_raw = (
        (session.subject.code if session.subject and session.subject.code else None)
        or (session.subject.name if session.subject else None)
    )
    subject_part = _sanitize_filename_part(subject_raw, "Subject")
    date_part = (session.start_time or datetime.now(timezone.utc)).strftime("%Y-%m-%d")

    if report_type == "sensor":
        return f"sensor_attendance_{section_part}_{subject_part}_{date_part}.csv"
    if report_type == "manual":
        return f"manual_attendance_{section_part}_{subject_part}_{date_part}.csv"
    return f"attendance_session_{session.id}.csv"


def _get_filtered_report_records(db: Session, session_id: int, report_type: str):
    """Fetch attendance records for a session filtered by capture type ('sensor', 'manual', or 'all')."""
    query = db.query(AttendanceRecord).filter(AttendanceRecord.session_id == session_id)
    if report_type == "sensor":
        records = (
            query.filter(AttendanceRecord.scan_method.in_([ScanMethod.RFID_CARD, ScanMethod.STM32_SERIAL]))
            .order_by(AttendanceRecord.timestamp.asc())
            .all()
        )
    elif report_type == "manual":
        records = (
            query.filter(AttendanceRecord.scan_method == ScanMethod.MANUAL_OVERRIDE)
            .order_by(AttendanceRecord.student_id.asc())
            .all()
        )
    else:
        records = query.order_by(AttendanceRecord.timestamp.asc()).all()
    return records


def _serialize_session(session: AttendanceSession) -> dict:
    return {
        "id": session.id,
        "class_id": session.class_id,
        "class_name": session.class_obj.name if session.class_obj else "Unknown Class",
        "section": session.class_obj.section if session.class_obj else "",
        "subject_id": session.subject_id,
        "subject_name": session.subject.name if session.subject else "Unknown Subject",
        "subject_code": session.subject.code if session.subject else "",
        "room_no": session.room_no,
        "start_time": session.start_time.isoformat() if session.start_time else None,
        "status": session.status.value,
    }


# -------------------------------------------------------------
# 1. Sessions Management
# -------------------------------------------------------------
@router.post("/sessions/start")
def start_session(
    payload: StartSessionRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Starts a new attendance session for the class and subject."""
    # Check if this teacher already has an active session
    active = (
        db.query(AttendanceSession)
        .filter(AttendanceSession.teacher_id == teacher.id, AttendanceSession.status == SessionStatus.ACTIVE)
        .first()
    )
    if active:
        # Auto-complete previously active session
        active.status = SessionStatus.COMPLETED
        active.end_time = datetime.now(timezone.utc)

    new_session = AttendanceSession(
        class_id=payload.class_id,
        subject_id=payload.subject_id,
        teacher_id=teacher.id,
        status=SessionStatus.ACTIVE,
        room_no=payload.room_no or "Lab-IoT-1",
        start_time=datetime.now(timezone.utc),
    )
    db.add(new_session)
    db.flush()

    teacher_rec = TeacherSessionRecord(
        session_id=new_session.id,
        teacher_id=teacher.id,
        check_in_time=datetime.now(timezone.utc),
    )
    db.add(teacher_rec)
    db.commit()
    db.refresh(new_session)

    return {
        "message": "Attendance session started successfully.",
        "session_id": new_session.id,
        "class_id": new_session.class_id,
        "subject_id": new_session.subject_id,
        "start_time": new_session.start_time.isoformat(),
        "status": new_session.status.value,
        "session": _serialize_session(new_session),
    }


@router.get("/sessions/active")
def get_active_session(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Retrieves the current active session for the teacher."""
    session = (
        db.query(AttendanceSession)
        .filter(AttendanceSession.teacher_id == teacher.id, AttendanceSession.status == SessionStatus.ACTIVE)
        .first()
    )
    if not session:
        return {"active": False, "session": None}

    return {
        "active": True,
        "session": _serialize_session(session),
    }


@router.get("/sessions/{session_id}/roster")
def get_session_roster(
    session_id: int,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """
    Returns the section's student roster for the session, merged with any existing
    attendance records (Hardware/Scanned or Manual) so scanned students appear
    automatically as Present and are never double-counted.
    """
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    cls = session.class_obj
    sub = session.subject

    students = (
        db.query(Student)
        .filter(Student.class_id == session.class_id, Student.is_active == True)
        .order_by(Student.id.asc())
        .all()
    )

    records = (
        db.query(AttendanceRecord)
        .filter(AttendanceRecord.session_id == session_id)
        .all()
    )
    rec_by_student = {r.student_id: r for r in records}

    roster = []
    for idx, stu in enumerate(students, start=1):
        rec = rec_by_student.get(stu.id)
        is_hw = bool(rec and rec.scan_method in (ScanMethod.RFID_CARD, ScanMethod.STM32_SERIAL))
        roster.append({
            "sl_no": idx,
            "student_id": stu.id,
            "name": stu.name,
            "roll_no": stu.roll_no,
            "usn": stu.usn,
            "rfid_uid": stu.rfid_uid,
            "section": stu.section,
            "status": rec.status.value if rec else AttendanceStatus.ABSENT.value,
            "method": "sensor" if is_hw else "manual",
            "scan_method": rec.scan_method.value if rec else None,
            "is_hardware_scanned": is_hw,
            "is_saved": bool(rec),
            "record_id": rec.id if rec else None,
            "timestamp": rec.timestamp.isoformat() if rec and rec.timestamp else None,
        })

    present_count = sum(1 for item in roster if item["status"] == "PRESENT")
    absent_count = sum(1 for item in roster if item["status"] == "ABSENT")

    return {
        "session_id": session.id,
        "class_id": session.class_id,
        "class_name": cls.name if cls else "Unknown Class",
        "section": cls.section if cls else "",
        "subject_id": session.subject_id,
        "subject_code": sub.code if sub else "",
        "subject_name": sub.name if sub else "Unknown Subject",
        "room_no": session.room_no,
        "start_time": session.start_time.isoformat() if session.start_time else None,
        "total_students": len(roster),
        "present_count": present_count,
        "absent_count": absent_count,
        "roster": roster,
    }


@router.post("/sessions/{session_id}/manual-attendance")
def save_manual_attendance(
    session_id: int,
    payload: BulkManualAttendanceRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """
    Saves manual attendance entries for the session into AttendanceRecord.
    Preserves existing hardware-scanned records when status is unchanged so
    scanned students are never double-counted or downgraded.
    """
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    existing_records = (
        db.query(AttendanceRecord)
        .filter(AttendanceRecord.session_id == session_id)
        .all()
    )
    existing_map = {r.student_id: r for r in existing_records}

    valid_student_ids = {
        s.id
        for s in db.query(Student.id).filter(Student.is_active == True).all()
    }

    now = datetime.now(timezone.utc)
    created_count = 0
    updated_count = 0
    preserved_count = 0

    for entry in payload.entries:
        if entry.student_id not in valid_student_ids:
            continue

        status_upper = (entry.status or "ABSENT").strip().upper()
        try:
            new_status = AttendanceStatus(status_upper)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status '{entry.status}'. Allowed: PRESENT, ABSENT, LATE",
            )

        existing = existing_map.get(entry.student_id)
        if existing:
            if existing.status == new_status:
                preserved_count += 1
                continue

            prev_status = existing.status.value
            correction = AttendanceCorrection(
                record_id=existing.id,
                session_id=session.id,
                student_id=entry.student_id,
                corrected_by_user_id=teacher.user_id,
                previous_status=prev_status,
                new_status=new_status.value,
                reason=(payload.reason or "Manual attendance update").strip(),
            )
            db.add(correction)

            existing.status = new_status
            existing.scan_method = ScanMethod.MANUAL_OVERRIDE
            existing.verification_status = (
                VerificationStatus.VERIFIED
                if new_status == AttendanceStatus.PRESENT
                else VerificationStatus.PENDING
            )
            existing.timestamp = now
            updated_count += 1
        else:
            rec = AttendanceRecord(
                session_id=session.id,
                student_id=entry.student_id,
                timestamp=now,
                status=new_status,
                verification_status=(
                    VerificationStatus.VERIFIED
                    if new_status == AttendanceStatus.PRESENT
                    else VerificationStatus.PENDING
                ),
                scan_method=ScanMethod.MANUAL_OVERRIDE,
                is_archived=False,
            )
            db.add(rec)
            existing_map[entry.student_id] = rec
            created_count += 1

    db.commit()

    present_count = (
        db.query(AttendanceRecord)
        .filter(
            AttendanceRecord.session_id == session.id,
            AttendanceRecord.status == AttendanceStatus.PRESENT,
        )
        .count()
    )
    absent_count = (
        db.query(AttendanceRecord)
        .filter(
            AttendanceRecord.session_id == session.id,
            AttendanceRecord.status == AttendanceStatus.ABSENT,
        )
        .count()
    )

    return {
        "message": f"Manual attendance saved: {present_count} Present, {absent_count} Absent.",
        "session_id": session.id,
        "present_count": present_count,
        "absent_count": absent_count,
        "created_count": created_count,
        "updated_count": updated_count,
        "preserved_count": preserved_count,
    }


@router.post("/attendance/manual-section")
def submit_manual_section_attendance(
    payload: SectionManualAttendanceRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """
    Completely decoupled Manual Attendance endpoint:
    Saves section-wise manual attendance (date, section, optional subject, student statuses)
    into ManualSectionAttendance and generates a ManualAttendanceReport without reading,
    requiring, modifying, or completing any Sensor AttendanceSession or AttendanceRecord.
    """
    date_str = (payload.date or "").strip()
    if not date_str:
        raise HTTPException(status_code=400, detail="Attendance date is required.")

    section_str = (payload.section or "").strip().upper()
    if section_str not in set("ABCDEFGHIJKL"):
        raise HTTPException(status_code=400, detail="Invalid section. Must be A through L.")

    if not payload.students:
        raise HTTPException(status_code=400, detail="Student attendance list cannot be empty.")

    class_name = f"CSE {section_str}"
    now = datetime.now(timezone.utc)

    # Resolve optional Subject label cleanly (read-only)
    sub_obj = None
    if payload.subject_id:
        sub_obj = db.query(Subject).filter(Subject.id == payload.subject_id).first()

    subject_label = (payload.subject_name or "").strip()
    subject_code_for_file = "Manual"
    if sub_obj:
        subject_label = f"{sub_obj.code} - {sub_obj.name}" if sub_obj.code != sub_obj.name else sub_obj.name
        subject_code_for_file = sub_obj.code or sub_obj.name
    elif subject_label:
        subject_code_for_file = subject_label.split(" - ")[0]

    existing_rows = (
        db.query(ManualSectionAttendance)
        .filter(
            ManualSectionAttendance.date == date_str,
            ManualSectionAttendance.section == section_str,
        )
        .all()
    )
    existing_by_usn = {row.usn.strip().upper(): row for row in existing_rows}

    created_count = 0
    updated_count = 0
    present_count = 0
    absent_count = 0
    report_rows = []
    ts_formatted = now.strftime("%Y-%m-%d %H:%M:%S")

    for stu in payload.students:
        status_upper = (stu.status or "PRESENT").strip().upper()
        try:
            att_status = AttendanceStatus(status_upper)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status '{stu.status}' for {stu.usn}. Allowed: PRESENT, ABSENT, LATE",
            )

        if att_status == AttendanceStatus.PRESENT:
            present_count += 1
        elif att_status == AttendanceStatus.ABSENT:
            absent_count += 1

        usn_key = stu.usn.strip().upper()
        existing = existing_by_usn.get(usn_key)
        if existing:
            existing.sl_no = stu.slNo
            existing.roll_no = stu.rollNo.strip()
            existing.student_name = stu.name.strip()
            existing.status = att_status
            existing.teacher_id = teacher.id
            existing.session_id = None
            existing.submitted_at = now
            updated_count += 1
        else:
            rec = ManualSectionAttendance(
                date=date_str,
                section=section_str,
                sl_no=stu.slNo,
                roll_no=stu.rollNo.strip(),
                usn=stu.usn.strip(),
                student_name=stu.name.strip(),
                status=att_status,
                teacher_id=teacher.id,
                session_id=None,
                submitted_at=now,
            )
            db.add(rec)
            existing_by_usn[usn_key] = rec
            created_count += 1

        report_rows.append({
            "sl_no": stu.slNo,
            "roll_no": stu.rollNo.strip(),
            "usn": stu.usn.strip(),
            "name": stu.name.strip(),
            "status": att_status.value,
            "timestamp": ts_formatted,
            "method": "manual",
        })

    total_count = len(payload.students)
    att_pct = f"{round((present_count / total_count) * 100, 1)}" if total_count > 0 else "0.0"
    section_part = _sanitize_filename_part(class_name, f"CSE_{section_str}")
    subject_part = _sanitize_filename_part(subject_code_for_file, "Manual")
    date_part = _sanitize_filename_part(date_str, now.strftime("%Y-%m-%d"))
    filename = f"manual_attendance_{section_part}_{subject_part}_{date_part}.csv"

    manual_report = ManualAttendanceReport(
        teacher_id=teacher.id,
        section=class_name,
        subject=subject_label,
        date=date_str,
        total_students=total_count,
        present_count=present_count,
        absent_count=absent_count,
        attendance_percentage=att_pct,
        filename=filename,
        rows_json=json.dumps(report_rows),
    )
    db.add(manual_report)
    db.commit()
    db.refresh(manual_report)

    return {
        "message": f"Manual attendance completed for {class_name} ({date_str}): {present_count} Present, {absent_count} Absent.",
        "date": date_str,
        "section": section_str,
        "subject": subject_label,
        "total_count": total_count,
        "present_count": present_count,
        "absent_count": absent_count,
        "created_count": created_count,
        "updated_count": updated_count,
        "report": _serialize_manual_report(manual_report),
    }


@router.post("/sessions/{session_id}/complete-sensor")
def complete_sensor_attendance(
    session_id: int,
    payload: Optional[CompleteSensorRequest] = None,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """
    Completes an active Sensor Attendance session:
    1. Marks session COMPLETED so no further scans are accepted.
    2. Finalizes hardware-scanned students as PRESENT ('sensor') and records
       remaining unscanned section students as ABSENT ('sensor').
    3. Automatically generates & persists a Sensor Attendance Report.
    """
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    if session.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="You do not own this session.")

    now = datetime.now(timezone.utc)
    session.status = SessionStatus.COMPLETED
    session.end_time = now

    t_rec = db.query(TeacherSessionRecord).filter(TeacherSessionRecord.session_id == session.id).first()
    if t_rec:
        t_rec.check_out_time = now

    # Disable any session-specific headcount timer
    timer = db.query(HeadcountTimerSetting).filter(HeadcountTimerSetting.session_id == session.id).first()
    if timer:
        timer.is_enabled = False

    # Existing attendance records in this session
    existing_recs = db.query(AttendanceRecord).filter(AttendanceRecord.session_id == session.id).all()
    rec_by_student_id = {r.student_id: r for r in existing_recs}

    # Fetch section students from DB
    db_students = (
        db.query(Student)
        .filter(Student.class_id == session.class_id, Student.is_active == True)
        .order_by(Student.id.asc())
        .all()
    )

    report_rows = []
    seen_rec_ids = set()

    if db_students:
        for idx, stu in enumerate(db_students, start=1):
            rec = rec_by_student_id.get(stu.id)
            if rec:
                seen_rec_ids.add(rec.id)
                is_sensor_present = rec.status == AttendanceStatus.PRESENT and rec.scan_method in (
                    ScanMethod.RFID_CARD,
                    ScanMethod.STM32_SERIAL,
                )
                status_val = AttendanceStatus.PRESENT.value if is_sensor_present else rec.status.value
                t_str = rec.timestamp.strftime("%Y-%m-%d %H:%M:%S") if (rec.timestamp and status_val == "PRESENT") else "-"
            else:
                # Record unscanned student as ABSENT for finalized sensor report
                absent_rec = AttendanceRecord(
                    session_id=session.id,
                    student_id=stu.id,
                    timestamp=now,
                    status=AttendanceStatus.ABSENT,
                    verification_status=VerificationStatus.PENDING,
                    scan_method=ScanMethod.RFID_CARD,
                    is_archived=False,
                )
                db.add(absent_rec)
                db.flush()
                seen_rec_ids.add(absent_rec.id)
                status_val = AttendanceStatus.ABSENT.value
                t_str = "-"

            tag_or_usn = (
                (stu.usn if stu.usn else None)
                or (stu.rfid_uid if stu.rfid_uid else None)
                or stu.student_id
                or stu.roll_no
            )
            report_rows.append({
                "sl_no": idx,
                "usn_or_tag": tag_or_usn,
                "name": stu.name,
                "status": status_val,
                "timestamp": t_str,
                "method": "sensor",
            })

        # Include any extra sensor-scanned student outside section roster
        extra_idx = len(report_rows)
        for rec in existing_recs:
            if rec.id not in seen_rec_ids and rec.scan_method in (ScanMethod.RFID_CARD, ScanMethod.STM32_SERIAL):
                extra_idx += 1
                stu = rec.student
                tag_or_usn = (
                    (stu.usn if stu and stu.usn else None)
                    or (stu.rfid_uid if stu and stu.rfid_uid else None)
                    or (stu.student_id if stu else None)
                    or (stu.roll_no if stu else "-")
                )
                report_rows.append({
                    "sl_no": extra_idx,
                    "usn_or_tag": tag_or_usn,
                    "name": stu.name if stu else "Unknown",
                    "status": rec.status.value,
                    "timestamp": rec.timestamp.strftime("%Y-%m-%d %H:%M:%S") if rec.timestamp else "-",
                    "method": "sensor",
                })
    else:
        # Fallback to provided section roster (or scanned records only) when DB has no students seeded for this section
        scanned_by_key = {}
        for rec in existing_recs:
            if rec.scan_method in (ScanMethod.RFID_CARD, ScanMethod.STM32_SERIAL):
                stu = rec.student
                if stu:
                    for key in (stu.usn, stu.rfid_uid, stu.student_id, stu.roll_no, stu.name):
                        if key:
                            scanned_by_key[key.strip().upper()] = (rec, stu)

        fallback_roster = (payload.roster if payload and payload.roster else None) or []
        used_rec_ids = set()
        for idx, item in enumerate(fallback_roster, start=1):
            match = None
            for k in (item.get("usn"), item.get("rollNo"), item.get("name")):
                if k and k.strip().upper() in scanned_by_key:
                    match = scanned_by_key[k.strip().upper()]
                    break
            if match:
                rec, stu = match
                used_rec_ids.add(rec.id)
                report_rows.append({
                    "sl_no": item.get("slNo", idx),
                    "usn_or_tag": item.get("usn") or stu.student_id or stu.roll_no,
                    "name": item.get("name") or stu.name,
                    "status": rec.status.value,
                    "timestamp": rec.timestamp.strftime("%Y-%m-%d %H:%M:%S") if rec.timestamp else "-",
                    "method": "sensor",
                })
            else:
                report_rows.append({
                    "sl_no": item.get("slNo", idx),
                    "usn_or_tag": item.get("usn") or item.get("rollNo") or "-",
                    "name": item.get("name") or "Unknown",
                    "status": "ABSENT",
                    "timestamp": "-",
                    "method": "sensor",
                })

        extra_idx = len(report_rows)
        for rec in existing_recs:
            if rec.id not in used_rec_ids and rec.scan_method in (ScanMethod.RFID_CARD, ScanMethod.STM32_SERIAL):
                extra_idx += 1
                stu = rec.student
                tag_or_usn = (
                    (stu.usn if stu and stu.usn else None)
                    or (stu.rfid_uid if stu and stu.rfid_uid else None)
                    or (stu.student_id if stu else None)
                    or (stu.roll_no if stu else "-")
                )
                report_rows.append({
                    "sl_no": extra_idx,
                    "usn_or_tag": tag_or_usn,
                    "name": stu.name if stu else "Unknown",
                    "status": rec.status.value,
                    "timestamp": rec.timestamp.strftime("%Y-%m-%d %H:%M:%S") if rec.timestamp else "-",
                    "method": "sensor",
                })

    # Latest AI headcount if recorded
    latest_hc = (
        db.query(HeadcountRecord)
        .filter(HeadcountRecord.session_id == session.id)
        .order_by(HeadcountRecord.timestamp.desc())
        .first()
    )
    ai_headcount = latest_hc.detected_count if latest_hc else None

    total_students = len(report_rows)
    present_count = sum(1 for r in report_rows if r["status"] == "PRESENT")
    absent_count = sum(1 for r in report_rows if r["status"] == "ABSENT")
    att_pct = f"{round((present_count / total_students) * 100, 1)}" if total_students > 0 else "0.0"

    class_label = session.class_obj.name if session.class_obj else "Unknown Class"
    sub_code = session.subject.code if session.subject and session.subject.code else ""
    sub_name = session.subject.name if session.subject else "Unknown Subject"
    subject_label = f"{sub_code} - {sub_name}" if sub_code and sub_code != sub_name else sub_name
    date_str = (session.start_time or now).strftime("%Y-%m-%d")
    filename = _build_report_filename(session, "sensor")

    generated_report = GeneratedReport(
        session_id=session.id,
        teacher_id=teacher.id,
        report_type="sensor",
        section=class_label,
        subject=subject_label,
        date=date_str,
        total_students=total_students,
        present_count=present_count,
        absent_count=absent_count,
        ai_headcount=ai_headcount,
        attendance_percentage=att_pct,
        filename=filename,
        rows_json=json.dumps(report_rows),
    )
    db.add(generated_report)
    db.commit()
    db.refresh(generated_report)

    return {
        "message": f"Sensor attendance completed for {class_label}: {present_count} Present, {absent_count} Absent.",
        "session_id": session.id,
        "report": _serialize_generated_report(generated_report),
    }


@router.get("/attendance/manual-section")
def get_manual_section_attendance(
    date: str = Query(..., description="Attendance date in YYYY-MM-DD"),
    section: str = Query(..., description="Section letter A-L"),
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Fetches previously submitted manual attendance for a given date and section."""
    date_str = date.strip()
    section_str = section.strip().upper()
    if section_str not in set("ABCDEFGHIJKL"):
        raise HTTPException(status_code=400, detail="Invalid section. Must be A through L.")

    rows = (
        db.query(ManualSectionAttendance)
        .filter(
            ManualSectionAttendance.date == date_str,
            ManualSectionAttendance.section == section_str,
        )
        .order_by(ManualSectionAttendance.sl_no.asc())
        .all()
    )

    return {
        "date": date_str,
        "section": section_str,
        "total_count": len(rows),
        "present_count": sum(1 for r in rows if r.status == AttendanceStatus.PRESENT),
        "absent_count": sum(1 for r in rows if r.status == AttendanceStatus.ABSENT),
        "records": [
            {
                "slNo": r.sl_no,
                "rollNo": r.roll_no,
                "usn": r.usn,
                "name": r.student_name,
                "status": r.status.value,
                "submitted_at": r.submitted_at.isoformat() if r.submitted_at else None,
            }
            for r in rows
        ],
    }


@router.get("/sessions/{session_id}/attendance")
def get_session_attendance(
    session_id: int,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns the attendance roster for a given session."""
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    records = (
        db.query(AttendanceRecord)
        .filter(AttendanceRecord.session_id == session_id)
        .order_by(AttendanceRecord.timestamp.desc())
        .all()
    )

    subj_name = session.subject.name if session.subject else "Unknown"
    subj_code = session.subject.code if session.subject else ""
    cls_name = session.class_obj.name if session.class_obj else "Unknown"

    items = []
    for r in records:
        stu = r.student
        is_hw = r.scan_method in (ScanMethod.RFID_CARD, ScanMethod.STM32_SERIAL)
        items.append({
            "record_id": r.id,
            "session_id": session.id,
            "session_status": session.status.value,
            "subject_name": subj_name,
            "subject_code": subj_code,
            "class_name": cls_name,
            "student_id": stu.id if stu else None,
            "roll_no": stu.roll_no if stu else "N/A",
            "usn": stu.usn if stu else None,
            "card_id": stu.student_id if stu else "N/A",
            "rfid_uid": stu.rfid_uid if stu else None,
            "name": stu.name if stu else "Unknown",
            "status": r.status.value,
            "verification_status": r.verification_status.value,
            "scan_method": r.scan_method.value,
            "method": _normalize_method(r.scan_method),
            "method_label": "RFID" if is_hw else "Manual",
            "timestamp": r.timestamp.isoformat() if r.timestamp else None,
        })

    return {
        "session_id": session.id,
        "subject_name": subj_name,
        "class_name": cls_name,
        "total_marked": len(items),
        "present_count": sum(1 for r in items if r["status"] == "PRESENT"),
        "absent_count": sum(1 for r in items if r["status"] == "ABSENT"),
        "records": items,
    }


@router.get("/attendance/all")
def get_all_attendance_records(
    session_id: Optional[int] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=300, ge=1, le=1000),
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Returns all recorded student attendance entries (live + historical) for this teacher."""
    query = (
        db.query(AttendanceRecord)
        .join(AttendanceSession, AttendanceRecord.session_id == AttendanceSession.id)
        .filter(AttendanceSession.teacher_id == teacher.id)
    )
    if session_id is not None:
        query = query.filter(AttendanceRecord.session_id == session_id)

    rows = (
        query.order_by(AttendanceRecord.timestamp.desc(), AttendanceRecord.id.desc())
        .limit(limit)
        .all()
    )

    q_norm = (search or "").strip().lower()
    items = []
    for r in rows:
        stu = r.student
        sess = r.session
        subj_name = sess.subject.name if (sess and sess.subject) else "Unknown"
        subj_code = sess.subject.code if (sess and sess.subject) else ""
        cls_name = sess.class_obj.name if (sess and sess.class_obj) else "Unknown"
        is_hw = r.scan_method in (ScanMethod.RFID_CARD, ScanMethod.STM32_SERIAL)

        if q_norm:
            haystack = " ".join([
                stu.name if stu else "",
                stu.roll_no if stu else "",
                (stu.usn or "") if stu else "",
                (stu.rfid_uid or "") if stu else "",
                (stu.student_id or "") if stu else "",
                subj_name,
                subj_code,
                cls_name,
                f"#{sess.id}" if sess else "",
            ]).lower()
            if q_norm not in haystack:
                continue

        items.append({
            "record_id": r.id,
            "session_id": r.session_id,
            "session_status": sess.status.value if sess else "UNKNOWN",
            "subject_name": subj_name,
            "subject_code": subj_code,
            "class_name": cls_name,
            "student_id": stu.id if stu else None,
            "roll_no": stu.roll_no if stu else "N/A",
            "usn": stu.usn if stu else None,
            "card_id": stu.student_id if stu else "N/A",
            "rfid_uid": stu.rfid_uid if stu else None,
            "name": stu.name if stu else "Unknown",
            "status": r.status.value,
            "verification_status": r.verification_status.value,
            "scan_method": r.scan_method.value,
            "method": _normalize_method(r.scan_method),
            "method_label": "RFID" if is_hw else "Manual",
            "timestamp": r.timestamp.isoformat() if r.timestamp else None,
        })

    return {
        "total_records": len(items),
        "present_count": sum(1 for r in items if r["status"] == "PRESENT"),
        "absent_count": sum(1 for r in items if r["status"] == "ABSENT"),
        "records": items,
    }


# -------------------------------------------------------------
# 2. Hardware / RFID Scan Endpoint (STM32 & UI Simulator)
# -------------------------------------------------------------
@router.post("/scan")
def process_scan(
    payload: ScanRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """
    Processes an RFID / Barcode scan from STM32 or the Dashboard Simulator.
    Applies all scan rules:
      1. Check if ID belongs to teacher -> detect separately, never add to student list!
      2. Check student exists -> reject invalid ID
      3. Check active session -> reject if no active session
      4. Reject duplicate scans for same student in the session
      5. Save record and return status
    """
    raw_id = payload.student_id.strip()

    # Rule 1: Check if scanned ID belongs to a Teacher
    is_teacher_id = db.query(Teacher).filter(
        (Teacher.employee_id.ilike(raw_id)) | (Teacher.employee_id.ilike(f"TCH-{raw_id}"))
    ).first()
    if is_teacher_id:
        return {
            "status": "TEACHER_DETECTED",
            "message": f"Teacher scanned ({is_teacher_id.name}). Verified session supervisor; not added to student list.",
            "teacher_id": is_teacher_id.employee_id,
        }

    # Find active session
    session_id = payload.session_id
    if session_id:
        session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    else:
        session = (
            db.query(AttendanceSession)
            .filter(AttendanceSession.teacher_id == teacher.id, AttendanceSession.status == SessionStatus.ACTIVE)
            .first()
        )

    # Rule 3: Reject if no active session
    if not session or session.status != SessionStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Scan rejected: No active attendance session found. Please start a session first.",
        )

    # Rule 2: Check student exists
    student = db.query(Student).filter(
        (Student.student_id.ilike(raw_id))
        | (Student.roll_no.ilike(raw_id))
        | (Student.usn.ilike(raw_id))
        | (Student.rfid_uid.ilike(raw_id))
    ).first()

    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scan rejected: Unknown card ID '{raw_id}'. No student registered with this identifier.",
        )

    # Rule 4: Reject duplicate scan (if already PRESENT/LATE; upgrade if marked ABSENT manually)
    existing_rec = db.query(AttendanceRecord).filter(
        AttendanceRecord.session_id == session.id,
        AttendanceRecord.student_id == student.id,
    ).first()

    now = datetime.now(timezone.utc)
    if existing_rec:
        if existing_rec.status == AttendanceStatus.ABSENT:
            existing_rec.status = AttendanceStatus.PRESENT
            existing_rec.verification_status = VerificationStatus.VERIFIED
            existing_rec.scan_method = ScanMethod.RFID_CARD
            existing_rec.timestamp = now
            db.commit()
            db.refresh(existing_rec)
            return {
                "status": "SUCCESS",
                "message": f"Attendance marked for {student.name}",
                "record": {
                    "record_id": existing_rec.id,
                    "student_id": student.id,
                    "roll_no": student.roll_no,
                    "card_id": student.student_id,
                    "name": student.name,
                    "status": existing_rec.status.value,
                    "verification_status": existing_rec.verification_status.value,
                    "scan_method": existing_rec.scan_method.value,
                    "timestamp": existing_rec.timestamp.isoformat(),
                },
            }
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate scan: Student {student.name} ({student.roll_no}) already marked present at {existing_rec.timestamp.strftime('%H:%M:%S')}.",
        )

    # Create Attendance Record
    new_record = AttendanceRecord(
        session_id=session.id,
        student_id=student.id,
        timestamp=now,
        status=AttendanceStatus.PRESENT,
        verification_status=VerificationStatus.VERIFIED,
        scan_method=ScanMethod.RFID_CARD,
        is_archived=False,
    )
    db.add(new_record)
    db.commit()
    db.refresh(new_record)

    return {
        "status": "SUCCESS",
        "message": f"Attendance marked for {student.name}",
        "record": {
            "record_id": new_record.id,
            "student_id": student.id,
            "roll_no": student.roll_no,
            "card_id": student.student_id,
            "name": student.name,
            "status": new_record.status.value,
            "verification_status": new_record.verification_status.value,
            "scan_method": new_record.scan_method.value,
            "timestamp": new_record.timestamp.isoformat(),
        }
    }


# -------------------------------------------------------------
# 3. Manual Correction (Audit Trail - Never Overwritten)
# -------------------------------------------------------------
@router.post("/attendance/correct")
def correct_attendance(
    payload: AttendanceCorrectionRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """
    Manually corrects a student's attendance record.
    Strictly requires a justification reason and records to immutable audit table.
    """
    if not payload.reason or not payload.reason.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A detailed reason is required for any manual attendance correction.",
        )

    record = db.query(AttendanceRecord).filter(AttendanceRecord.id == payload.record_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Attendance record not found.")

    prev_status = record.status.value
    new_status = payload.new_status.upper()

    try:
        status_enum = AttendanceStatus(new_status)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid status '{new_status}'. Allowed: PRESENT, ABSENT, LATE")

    # Record audit log
    correction = AttendanceCorrection(
        record_id=record.id,
        session_id=record.session_id,
        student_id=record.student_id,
        corrected_by_user_id=teacher.user_id,
        previous_status=prev_status,
        new_status=new_status,
        reason=payload.reason.strip(),
    )
    db.add(correction)

    # Update current status
    record.status = status_enum
    record.scan_method = ScanMethod.MANUAL_OVERRIDE
    db.commit()

    return {
        "message": f"Attendance status updated from {prev_status} to {new_status}.",
        "record_id": record.id,
        "new_status": new_status,
        "audit_id": correction.id,
    }


# -------------------------------------------------------------
# 4. Headcount & Settings
# -------------------------------------------------------------
@router.get("/headcount/settings")
def get_headcount_settings(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Retrieves camera and timer settings, masking sensitive RTSP passwords."""
    setting = db.query(HeadcountTimerSetting).filter(HeadcountTimerSetting.session_id == None).first()
    if not setting:
        setting = HeadcountTimerSetting(
            session_id=None,
            interval_minutes=15,
            is_enabled=True,
            camera_source="0",
            camera_type=CameraType.WEBCAM,
        )
        db.add(setting)
        db.commit()
        db.refresh(setting)

    masked_pw = "********" if setting.rtsp_password else None
    return {
        "id": setting.id,
        "interval_minutes": setting.interval_minutes,
        "is_enabled": setting.is_enabled,
        "camera_source": setting.camera_source,
        "camera_type": setting.camera_type.value,
        "rtsp_username": setting.rtsp_username,
        "rtsp_password_masked": masked_pw,
        "last_run_at": setting.last_run_at.isoformat() if setting.last_run_at else None,
    }


@router.put("/headcount/settings")
def update_headcount_settings(
    payload: TimerSettingUpdateRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Updates headcount interval and camera source config."""
    setting = db.query(HeadcountTimerSetting).filter(HeadcountTimerSetting.session_id == None).first()
    if not setting:
        setting = HeadcountTimerSetting(session_id=None)
        db.add(setting)

    setting.interval_minutes = max(1, payload.interval_minutes)
    setting.is_enabled = payload.is_enabled
    setting.camera_source = payload.camera_source
    setting.camera_type = CameraType(payload.camera_type) if payload.camera_type in ["WEBCAM", "RTSP_CCTV"] else CameraType.WEBCAM
    if payload.rtsp_username is not None:
        setting.rtsp_username = payload.rtsp_username
    if payload.rtsp_password and payload.rtsp_password != "********":
        setting.rtsp_password = payload.rtsp_password

    db.commit()
    return {"message": "Headcount settings updated successfully."}


@router.post("/headcount/run")
def trigger_headcount_run(
    session_id: Optional[int] = None,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """
    Manually triggers an instantaneous headcount execution.
    (Step 6 wires the live camera frame count; count is evaluated against RFID swipes).
    """
    active_session = None
    if session_id:
        active_session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not active_session:
        active_session = (
            db.query(AttendanceSession)
            .filter(AttendanceSession.teacher_id == teacher.id, AttendanceSession.status == SessionStatus.ACTIVE)
            .first()
        )

    if not active_session:
        raise HTTPException(status_code=400, detail="Cannot run headcount: No active attendance session.")

    rfid_swipes = (
        db.query(AttendanceRecord)
        .filter(AttendanceRecord.session_id == active_session.id, AttendanceRecord.status == AttendanceStatus.PRESENT)
        .count()
    )

    # For Step 2 foundation, detected matches or notes
    detected = rfid_swipes
    status_hc = "MATCH"

    now = datetime.now(timezone.utc)
    record = HeadcountRecord(
        session_id=active_session.id,
        timestamp=now,
        detected_count=detected,
        expected_count=rfid_swipes,
        status=status_hc,
        is_archived=False,
    )
    db.add(record)
    db.commit()

    return {
        "message": "Headcount executed successfully.",
        "session_id": active_session.id,
        "headcount_detected": detected,
        "rfid_swipes_count": rfid_swipes,
        "status": status_hc,
        "timestamp": now.isoformat(),
    }


@router.get("/headcount/history")
def get_headcount_history(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Retrieves history of headcount snapshots and runs."""
    records = db.query(HeadcountRecord).order_by(HeadcountRecord.timestamp.desc()).limit(20).all()
    return [
        {
            "id": h.id,
            "session_id": h.session_id,
            "timestamp": h.timestamp.isoformat() if h.timestamp else None,
            "detected_count": h.detected_count,
            "expected_count": h.expected_count,
            "status": h.status.value,
        }
        for h in records
    ]


# -------------------------------------------------------------
# 5. Verification Review
# -------------------------------------------------------------
@router.post("/verification/review")
def review_verification_log(
    payload: VerificationReviewRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Submits teacher review notes on a verification discrepancy log."""
    log = db.query(VerificationLog).filter(VerificationLog.id == payload.log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="Verification log not found.")

    log.review_status = ReviewStatus(payload.review_status)
    log.reviewer_notes = payload.reviewer_notes
    log.reviewed_by_user_id = teacher.user_id
    db.commit()

    return {"message": "Verification discrepancy reviewed successfully.", "log_id": log.id}


# -------------------------------------------------------------
# 6. Reports (Summary, Copy & CSV Export — Sensor vs Manual)
# -------------------------------------------------------------
@router.get("/reports/summary")
def get_report_summary(
    session_id: int,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns separate counts and filenames for Sensor vs Manual records in a session."""
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    sensor_recs = _get_filtered_report_records(db, session_id, "sensor")
    manual_recs = _get_filtered_report_records(db, session_id, "manual")

    return {
        "session_id": session.id,
        "class_name": session.class_obj.name if session.class_obj else "Class",
        "subject_code": session.subject.code if session.subject else "",
        "subject_name": session.subject.name if session.subject else "Subject",
        "start_time": session.start_time.isoformat() if session.start_time else None,
        "sensor": {
            "total": len(sensor_recs),
            "present": sum(1 for r in sensor_recs if r.status == AttendanceStatus.PRESENT),
            "absent": sum(1 for r in sensor_recs if r.status == AttendanceStatus.ABSENT),
            "filename": _build_report_filename(session, "sensor"),
        },
        "manual": {
            "total": len(manual_recs),
            "present": sum(1 for r in manual_recs if r.status == AttendanceStatus.PRESENT),
            "absent": sum(1 for r in manual_recs if r.status == AttendanceStatus.ABSENT),
            "filename": _build_report_filename(session, "manual"),
        },
    }


@router.get("/reports/copy")
def copy_attendance_report(
    session_id: int,
    type: Optional[str] = Query(default=None, description="Filter report by 'sensor' or 'manual'"),
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Formats attendance for direct 1-click clipboard copying, separated by sensor vs manual."""
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    report_type = (type or "all").strip().lower()
    if report_type not in ("all", "sensor", "manual"):
        raise HTTPException(status_code=400, detail="Invalid report type. Use 'sensor' or 'manual'.")

    records = _get_filtered_report_records(db, session_id, report_type)
    class_label = session.class_obj.name if session.class_obj else "Class"
    sub_code = session.subject.code if session.subject and session.subject.code else ""
    sub_name = session.subject.name if session.subject else "Subject"
    subject_label = f"{sub_code} - {sub_name}" if sub_code and sub_code != sub_name else sub_name
    date_label = session.start_time.strftime("%Y-%m-%d %H:%M") if session.start_time else "N/A"
    filename = _build_report_filename(session, report_type)

    if report_type == "sensor":
        lines = [
            f"Automatic / Sensor Attendance Report: {class_label} | {subject_label}",
            f"Session #{session.id} | Date: {date_label} | Total Recorded: {len(records)}",
            "Sl. No.\tStudent Name\tUSN/Tag ID\tStatus\tTimestamp\tMethod",
        ]
        for idx, r in enumerate(records, start=1):
            stu = r.student
            tag_or_usn = (
                (stu.usn if stu and stu.usn else None)
                or (stu.rfid_uid if stu and stu.rfid_uid else None)
                or (stu.student_id if stu else None)
                or (stu.roll_no if stu else "-")
            )
            t_str = r.timestamp.strftime("%Y-%m-%d %H:%M:%S") if r.timestamp else "-"
            lines.append(f"{idx}\t{stu.name if stu else '-'}\t{tag_or_usn}\t{r.status.value}\t{t_str}\tsensor")
    elif report_type == "manual":
        present_cnt = sum(1 for r in records if r.status == AttendanceStatus.PRESENT)
        absent_cnt = sum(1 for r in records if r.status == AttendanceStatus.ABSENT)
        lines = [
            f"Manual Attendance Report: {class_label} | {subject_label}",
            f"Session #{session.id} | Date: {date_label} | Present: {present_cnt} | Absent: {absent_cnt}",
            "Sl. No.\tStudent Name\tStatus\tTimestamp\tMethod",
        ]
        for idx, r in enumerate(records, start=1):
            stu = r.student
            t_str = r.timestamp.strftime("%Y-%m-%d %H:%M:%S") if r.timestamp else "-"
            lines.append(f"{idx}\t{stu.name if stu else '-'}\t{r.status.value}\t{t_str}\tmanual")
    else:
        lines = [
            f"Session Attendance: {class_label} - {sub_name}",
            f"Date: {date_label}",
            "Roll No\tName\tStatus\tTime",
        ]
        for r in records:
            stu = r.student
            t_str = r.timestamp.strftime("%H:%M:%S") if r.timestamp else "-"
            lines.append(f"{stu.roll_no if stu else '-'}\t{stu.name if stu else '-'}\t{r.status.value}\t{t_str}")

    return {
        "report_text": "\n".join(lines),
        "type": report_type,
        "count": len(records),
        "present_count": sum(1 for r in records if r.status == AttendanceStatus.PRESENT),
        "absent_count": sum(1 for r in records if r.status == AttendanceStatus.ABSENT),
        "filename": filename,
    }


@router.get("/reports/csv", response_class=PlainTextResponse)
def export_attendance_csv(
    session_id: int,
    type: Optional[str] = Query(default=None, description="Filter CSV by 'sensor' or 'manual'"),
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Exports session attendance as downloadable CSV, separated by sensor vs manual."""
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    report_type = (type or "all").strip().lower()
    if report_type not in ("all", "sensor", "manual"):
        raise HTTPException(status_code=400, detail="Invalid report type. Use 'sensor' or 'manual'.")

    records = _get_filtered_report_records(db, session_id, report_type)
    filename = _build_report_filename(session, report_type)

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")

    if report_type == "sensor":
        writer.writerow(["Sl. No.", "Student Name", "USN/Tag ID", "Status", "Timestamp", "Method"])
        for idx, r in enumerate(records, start=1):
            stu = r.student
            tag_or_usn = (
                (stu.usn if stu and stu.usn else None)
                or (stu.rfid_uid if stu and stu.rfid_uid else None)
                or (stu.student_id if stu else None)
                or (stu.roll_no if stu else "")
            )
            t_str = r.timestamp.strftime("%Y-%m-%d %H:%M:%S") if r.timestamp else ""
            writer.writerow([idx, stu.name if stu else "", tag_or_usn, r.status.value, t_str, "sensor"])
    elif report_type == "manual":
        writer.writerow(["Sl. No.", "Student Name", "Status", "Timestamp", "Method"])
        for idx, r in enumerate(records, start=1):
            stu = r.student
            t_str = r.timestamp.strftime("%Y-%m-%d %H:%M:%S") if r.timestamp else ""
            writer.writerow([idx, stu.name if stu else "", r.status.value, t_str, "manual"])
    else:
        writer.writerow(["Roll No", "Student ID", "Name", "Status", "Verification", "Scan Method", "Timestamp"])
        for r in records:
            stu = r.student
            t_str = r.timestamp.strftime("%Y-%m-%d %H:%M:%S") if r.timestamp else ""
            writer.writerow([
                stu.roll_no if stu else "",
                stu.student_id if stu else "",
                stu.name if stu else "",
                r.status.value,
                r.verification_status.value,
                r.scan_method.value,
                t_str,
            ])

    return PlainTextResponse(
        content=buf.getvalue().rstrip("\n"),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/reports/generated")
def list_generated_reports(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns decoupled Sensor reports (GeneratedReport) and Manual reports (ManualAttendanceReport), newest first."""
    sensor_rows = (
        db.query(GeneratedReport)
        .filter(GeneratedReport.teacher_id == teacher.id, GeneratedReport.report_type == "sensor")
        .order_by(GeneratedReport.created_at.desc(), GeneratedReport.id.desc())
        .all()
    )
    manual_rows = (
        db.query(ManualAttendanceReport)
        .filter(ManualAttendanceReport.teacher_id == teacher.id)
        .order_by(ManualAttendanceReport.created_at.desc(), ManualAttendanceReport.id.desc())
        .all()
    )
    sensor_reports = [_serialize_generated_report(r) for r in sensor_rows]
    manual_reports = [_serialize_manual_report(r) for r in manual_rows]
    combined = sorted(
        sensor_reports + manual_reports,
        key=lambda x: (x.get("created_at") or "", x.get("id") or 0),
        reverse=True,
    )
    return {
        "reports": combined,
        "sensor_reports": sensor_reports,
        "manual_reports": manual_reports,
    }


def _resolve_report_by_id_and_type(db: Session, teacher_id: int, report_id: int, report_type: Optional[str]):
    kind = (report_type or "").strip().lower()
    if kind == "manual":
        rep = db.query(ManualAttendanceReport).filter(ManualAttendanceReport.id == report_id).first()
        if not rep:
            raise HTTPException(status_code=404, detail="Manual report not found.")
        if rep.teacher_id != teacher_id:
            raise HTTPException(status_code=403, detail="You do not own this report.")
        return "manual", rep
    if kind == "sensor":
        rep = db.query(GeneratedReport).filter(GeneratedReport.id == report_id).first()
        if not rep:
            raise HTTPException(status_code=404, detail="Sensor report not found.")
        if rep.teacher_id != teacher_id:
            raise HTTPException(status_code=403, detail="You do not own this report.")
        return "sensor", rep

    # Fallback when type is omitted: check GeneratedReport then ManualAttendanceReport
    rep = db.query(GeneratedReport).filter(GeneratedReport.id == report_id).first()
    if rep:
        if rep.teacher_id != teacher_id:
            raise HTTPException(status_code=403, detail="You do not own this report.")
        return rep.report_type, rep
    m_rep = db.query(ManualAttendanceReport).filter(ManualAttendanceReport.id == report_id).first()
    if m_rep:
        if m_rep.teacher_id != teacher_id:
            raise HTTPException(status_code=403, detail="You do not own this report.")
        return "manual", m_rep
    raise HTTPException(status_code=404, detail="Generated report not found.")


@router.get("/reports/generated/{report_id}/copy")
def copy_generated_report(
    report_id: int,
    type: Optional[str] = Query(default=None, description="'sensor' or 'manual'"),
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Formats a stored Sensor or Manual report for clipboard copy & preview."""
    kind, rep = _resolve_report_by_id_and_type(db, teacher.id, report_id, type)

    try:
        rows = json.loads(rep.rows_json) if rep.rows_json else []
    except Exception:
        rows = []

    sub_str = f" | Subject: {rep.subject}" if rep.subject else ""
    if kind == "sensor":
        hc_str = f" | AI Headcount: {rep.ai_headcount}" if getattr(rep, "ai_headcount", None) is not None else ""
        lines = [
            f"Automatic / Sensor Attendance Report — Session #{rep.session_id}",
            f"Section: {rep.section}{sub_str} | Date: {rep.date}",
            f"Total: {rep.total_students} | Present: {rep.present_count} | Absent: {rep.absent_count}{hc_str} | Attendance: {rep.attendance_percentage}%",
            "Sl. No.\tUSN/Tag ID\tStudent Name\tStatus\tScan Timestamp\tMethod",
        ]
        for row in rows:
            lines.append(
                f"{row.get('sl_no', '')}\t{row.get('usn_or_tag', '-')}\t{row.get('name', '-')}\t{row.get('status', '-')}\t{row.get('timestamp', '-')}\tsensor"
            )
    else:
        lines = [
            f"Manual Attendance Report — {rep.section} (#{rep.id})",
            f"Section: {rep.section}{sub_str} | Date: {rep.date}",
            f"Total: {rep.total_students} | Present: {rep.present_count} | Absent: {rep.absent_count} | Attendance: {rep.attendance_percentage}%",
            "Sl. No.\tTest Roll\tUSN\tStudent Name\tStatus\tTimestamp\tMethod",
        ]
        for row in rows:
            lines.append(
                f"{row.get('sl_no', '')}\t{row.get('roll_no', '-')}\t{row.get('usn', '-')}\t{row.get('name', '-')}\t{row.get('status', '-')}\t{row.get('timestamp', '-')}\tmanual"
            )

    return {
        "report_text": "\n".join(lines),
        "report_type": kind,
        "filename": rep.filename,
    }


@router.get("/reports/generated/{report_id}/csv", response_class=PlainTextResponse)
def export_generated_report_csv(
    report_id: int,
    type: Optional[str] = Query(default=None, description="'sensor' or 'manual'"),
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Exports a stored Sensor or Manual report as a downloadable CSV without mixing types."""
    kind, rep = _resolve_report_by_id_and_type(db, teacher.id, report_id, type)

    try:
        rows = json.loads(rep.rows_json) if rep.rows_json else []
    except Exception:
        rows = []

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")

    if kind == "sensor":
        writer.writerow(["Sl. No.", "USN/Tag ID", "Student Name", "Status", "Scan Timestamp", "Method"])
        for row in rows:
            writer.writerow([
                row.get("sl_no", ""),
                row.get("usn_or_tag", ""),
                row.get("name", ""),
                row.get("status", ""),
                row.get("timestamp", ""),
                "sensor",
            ])
    else:
        writer.writerow(["Sl. No.", "Test Roll", "USN", "Student Name", "Status", "Timestamp", "Method"])
        for row in rows:
            writer.writerow([
                row.get("sl_no", ""),
                row.get("roll_no", ""),
                row.get("usn", ""),
                row.get("name", ""),
                row.get("status", ""),
                row.get("timestamp", ""),
                "manual",
            ])

    return PlainTextResponse(
        content=buf.getvalue().rstrip("\n"),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={rep.filename}"},
    )


# -------------------------------------------------------------
# 7. Teacher Profile
# -------------------------------------------------------------
@router.get("/teacher/profile")
def get_teacher_profile(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns the authenticated teacher's profile details."""
    return {
        "id": teacher.id,
        "employee_id": teacher.employee_id,
        "name": teacher.name,
        "department": teacher.department,
        "email": teacher.user.email if teacher.user else f"{teacher.employee_id.lower()}@university.edu",
        "designation": "Assistant Professor",
    }


# -------------------------------------------------------------
# 8. Classes & Subjects (for session start dropdowns)
# -------------------------------------------------------------
@router.get("/teacher/classes")
def get_all_classes(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns all active classes for session start dropdown."""
    classes = db.query(Class).filter(Class.is_active == True).all()
    return [
        {
            "id": c.id,
            "name": c.name,
            "department": c.department,
            "semester": c.semester,
            "section": c.section,
        }
        for c in classes
    ]


@router.get("/teacher/subjects")
def get_all_subjects(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns all active subjects for session start dropdown."""
    subjects = db.query(Subject).filter(Subject.is_active == True).all()
    return [
        {
            "id": s.id,
            "code": s.code,
            "name": s.name,
            "department": s.department,
            "semester": s.semester,
        }
        for s in subjects
    ]


# -------------------------------------------------------------
# 9. All Sessions (for reports dropdown)
# -------------------------------------------------------------
@router.get("/sessions/all")
def get_all_sessions(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns all sessions created by this teacher, newest first."""
    sessions = (
        db.query(AttendanceSession)
        .filter(AttendanceSession.teacher_id == teacher.id)
        .order_by(AttendanceSession.start_time.desc())
        .all()
    )
    return [
        {
            "id": s.id,
            "class_name": s.class_obj.name if s.class_obj else "Unknown",
            "subject_name": s.subject.name if s.subject else "Unknown",
            "subject_code": s.subject.code if s.subject else "",
            "room_no": s.room_no,
            "start_time": s.start_time.isoformat() if s.start_time else None,
            "end_time": s.end_time.isoformat() if s.end_time else None,
            "status": s.status.value,
        }
        for s in sessions
    ]


# -------------------------------------------------------------
# 10. End Session
# -------------------------------------------------------------
@router.post("/sessions/{session_id}/end")
def end_session(
    session_id: int,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Marks the given session as COMPLETED."""
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    if session.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="You do not own this session.")
    if session.status != SessionStatus.ACTIVE:
        raise HTTPException(status_code=400, detail="Session is not active.")

    session.status = SessionStatus.COMPLETED
    session.end_time = datetime.now(timezone.utc)
    db.commit()
    return {"message": "Session ended successfully.", "session_id": session_id}


# -------------------------------------------------------------
# 11. Verification Logs
# -------------------------------------------------------------
@router.get("/verification/logs")
def get_verification_logs(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns all verification discrepancy logs, newest first."""
    logs = (
        db.query(VerificationLog)
        .order_by(VerificationLog.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": log.id,
            "session_id": log.session_id,
            "discrepancy_type": log.discrepancy_type.value if log.discrepancy_type else None,
            "severity": log.severity.value if log.severity else None,
            "rfid_count": log.rfid_swipes_count,
            "camera_count": log.headcount_detected,
            "discrepancy_count": abs((log.headcount_detected or 0) - (log.rfid_swipes_count or 0)),
            "review_status": log.review_status.value if log.review_status else "PENDING_REVIEW",
            "reviewer_notes": log.reviewer_notes,
            "created_at": log.created_at.isoformat() if log.created_at else None,
        }
        for log in logs
    ]


# -------------------------------------------------------------
# 12. Student Issue Requests (teacher view)
# -------------------------------------------------------------
@router.get("/teacher/issues")
def get_all_student_issues(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns all student issue/dispute requests for teacher review."""
    issues = (
        db.query(AttendanceIssueRequest)
        .order_by(AttendanceIssueRequest.created_at.desc())
        .all()
    )
    result = []
    for iss in issues:
        stu = iss.student
        result.append({
            "id": iss.id,
            "student_name": stu.name if stu else "Unknown",
            "roll_no": stu.roll_no if stu else "N/A",
            "session_id": iss.session_id,
            "issue_type": iss.issue_type,
            "description": iss.description,
            "status": iss.status,
            "teacher_remarks": iss.teacher_remarks,
            "created_at": iss.created_at.isoformat() if iss.created_at else None,
            "resolved_at": iss.resolved_at.isoformat() if iss.resolved_at else None,
        })
    return result


@router.post("/teacher/issues/resolve")
def resolve_student_issue(
    payload: IssueResolveRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Teacher resolves or updates a student issue request."""
    issue = db.query(AttendanceIssueRequest).filter(AttendanceIssueRequest.id == payload.issue_id).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue request not found.")

    issue.status = payload.new_status
    issue.teacher_remarks = payload.teacher_remarks
    if payload.new_status in ("APPROVED", "REJECTED"):
        issue.resolved_at = datetime.now(timezone.utc)

    db.commit()
    return {"message": f"Issue #{payload.issue_id} updated to {payload.new_status}."}
