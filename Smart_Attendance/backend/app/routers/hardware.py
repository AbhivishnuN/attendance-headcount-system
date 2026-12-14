from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models import (
    AttendanceRecord,
    AttendanceSession,
    AttendanceStatus,
    ScanMethod,
    SessionStatus,
    Student,
    VerificationStatus,
)

router = APIRouter(prefix="/api/hardware", tags=["Hardware RFID Bridge"])


class HardwareRfidScanRequest(BaseModel):
    rfid_uid: str


def _get_latest_active_session(db: Session):
    return (
        db.query(AttendanceSession)
        .filter(AttendanceSession.status == SessionStatus.ACTIVE)
        .order_by(AttendanceSession.start_time.desc(), AttendanceSession.id.desc())
        .first()
    )


@router.get("/status")
def get_hardware_status(db: Session = Depends(get_db)):
    """Lets the laptop RFID bridge check if a teacher has started an active session."""
    active_session = _get_latest_active_session(db)
    if not active_session:
        return {
            "session_active": False,
            "session_id": None,
            "subject": None,
        }
    return {
        "session_active": True,
        "session_id": active_session.id,
        "subject": active_session.subject.name if active_session.subject else None,
    }


@router.post("/rfid-scan")
def hardware_rfid_scan(
    payload: HardwareRfidScanRequest,
    db: Session = Depends(get_db),
):
    """
    Teacher-gated hardware RFID scan endpoint:
    1. Normalizes rfid_uid (strip whitespace + uppercase).
    2. STRICT SESSION GATE: rejects without writing anything if no active session exists.
    3. Matches student by rfid_uid (case-insensitive, ignoring spaces).
    4. Prevents duplicate scans in the active session and inserts new RFID attendance record.
    """
    normalized_uid = "".join((payload.rfid_uid or "").split()).upper()

    # STRICT SESSION GATE
    active_session = _get_latest_active_session(db)
    if not active_session:
        return {
            "status": "NO_SESSION",
            "student_name": "",
            "message": "Session Inactive",
        }

    if not normalized_uid:
        return {
            "status": "UNKNOWN",
            "student_name": "",
            "message": "Unknown Card",
        }

    student = (
        db.query(Student)
        .filter(
            Student.rfid_uid.isnot(None),
            func.upper(func.replace(Student.rfid_uid, " ", "")) == normalized_uid,
        )
        .first()
    )
    if not student:
        return {
            "status": "UNKNOWN",
            "student_name": "",
            "message": "Unknown Card",
        }

    existing_rec = (
        db.query(AttendanceRecord)
        .filter(
            AttendanceRecord.session_id == active_session.id,
            AttendanceRecord.student_id == student.id,
        )
        .first()
    )

    now = datetime.now(timezone.utc)
    if existing_rec:
        if existing_rec.status == AttendanceStatus.ABSENT:
            existing_rec.status = AttendanceStatus.PRESENT
            existing_rec.verification_status = VerificationStatus.VERIFIED
            existing_rec.scan_method = ScanMethod.RFID_CARD
            existing_rec.timestamp = now
            db.commit()
            return {
                "status": "OK",
                "student_name": student.name,
                "message": "Present",
            }
        return {
            "status": "DUPLICATE",
            "student_name": student.name,
            "message": "Already Scanned",
        }

    new_record = AttendanceRecord(
        session_id=active_session.id,
        student_id=student.id,
        timestamp=now,
        status=AttendanceStatus.PRESENT,
        verification_status=VerificationStatus.VERIFIED,
        scan_method=ScanMethod.RFID_CARD,
        is_archived=False,
    )
    db.add(new_record)
    db.commit()

    return {
        "status": "OK",
        "student_name": student.name,
        "message": "Present",
    }
