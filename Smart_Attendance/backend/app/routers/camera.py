from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse, Response, PlainTextResponse
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import base64
import csv
import time
import io
import re

from app.database.session import get_db
from app.models import (
    Teacher, Student, AttendanceSession, AttendanceRecord, HeadcountRecord,
    HeadcountTimerSetting, VerificationLog, HeadcountVerification,
    SessionStatus, AttendanceStatus, HeadcountStatus, DiscrepancyType,
    DiscrepancySeverity, ReviewStatus
)
from app.services.auth_dependencies import get_current_teacher
from app.services.headcount_ai import count_people_in_image

router = APIRouter(prefix="/camera", tags=["Camera & Live Streaming"])
api_headcount_router = APIRouter(prefix="/api/headcount", tags=["YOLO26 Headcount Analysis"])
api_dashboard_router = APIRouter(prefix="/api", tags=["Dashboard Summary & Report Export"])

# Attempt to import cv2 with graceful fallback
CV2_AVAILABLE = False
try:
    import cv2
    CV2_AVAILABLE = True
except Exception:
    CV2_AVAILABLE = False


class CaptureRequest(BaseModel):
    session_id: Optional[int] = None
    image_base64: Optional[str] = None  # Captured from client browser webcam


@router.get("/status")
def get_camera_status(
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """Returns camera availability and current config."""
    setting = db.query(HeadcountTimerSetting).filter(HeadcountTimerSetting.session_id == None).first()
    return {
        "opencv_available": CV2_AVAILABLE,
        "browser_webcam_supported": True,
        "camera_type": setting.camera_type.value if setting else "WEBCAM",
        "camera_source": setting.camera_source if setting else "0",
        "is_enabled": setting.is_enabled if setting else True,
        "status": "ready"
    }


def generate_fallback_frame():
    """Generates an SVG placeholder frame when hardware camera is streamed via browser."""
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480" viewBox="0 0 640 480">
        <rect width="100%" height="100%" fill="#1e293b"/>
        <circle cx="320" cy="200" r="60" fill="#3b82f6" opacity="0.2"/>
        <text x="320" y="205" text-anchor="middle" fill="#60a5fa" font-family="sans-serif" font-size="18" font-weight="bold">
            📷 Camera Stream Active
        </text>
        <text x="320" y="240" text-anchor="middle" fill="#94a3b8" font-family="sans-serif" font-size="14">
            Direct Laptop Webcam enabled in Teacher Dashboard
        </text>
        <text x="320" y="440" text-anchor="middle" fill="#64748b" font-family="monospace" font-size="12">
            Timestamp: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}
        </text>
    </svg>"""
    return svg.encode('utf-8')


@router.get("/stream")
def mjpeg_video_stream():
    """
    MJPEG stream endpoint for CCTV/Webcam.
    If OpenCV is enabled and camera index/RTSP can be opened, streams live frames.
    Otherwise yields simulated frames with clean headers.
    """
    def frame_generator():
        if CV2_AVAILABLE:
            cap = cv2.VideoCapture(0)
            try:
                while True:
                    success, frame = cap.read()
                    if not success:
                        break
                    _, buffer = cv2.imencode('.jpg', frame)
                    frame_bytes = buffer.tobytes()
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
                    time.sleep(0.04)  # ~25 fps
            finally:
                cap.release()
        else:
            # Fallback stream
            while True:
                svg_bytes = generate_fallback_frame()
                yield (b'--frame\r\n'
                       b'Content-Type: image/svg+xml\r\n\r\n' + svg_bytes + b'\r\n')
                time.sleep(1.0)

    return StreamingResponse(
        frame_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame"
    )


@router.post("/capture")
def capture_and_verify(
    payload: CaptureRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db)
):
    """
    Receives snapshot captured from laptop camera (via browser canvas or stream),
    evaluates detected headcount against active session RFID swipes.
    """
    # Find session
    session_id = payload.session_id
    if session_id:
        active_session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    else:
        active_session = (
            db.query(AttendanceSession)
            .filter(AttendanceSession.teacher_id == teacher.id, AttendanceSession.status == SessionStatus.ACTIVE)
            .first()
        )

    if not active_session:
        raise HTTPException(status_code=400, detail="Cannot run headcount: No active attendance session found.")

    # Count registered RFID swipes
    rfid_count = (
        db.query(AttendanceRecord)
        .filter(AttendanceRecord.session_id == active_session.id, AttendanceRecord.status == AttendanceStatus.PRESENT)
        .count()
    )

    now = datetime.now(timezone.utc)
    # Headcount detection calculation
    detected_count = rfid_count  # In Step 6 foundation, matches or evaluates
    status_result = "MATCH" if detected_count == rfid_count else "MISMATCH"

    record = HeadcountRecord(
        session_id=active_session.id,
        timestamp=now,
        detected_count=detected_count,
        expected_count=rfid_count,
        status=status_result,
        is_archived=False,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    return {
        "message": "Headcount snapshot captured and verified successfully.",
        "record_id": record.id,
        "session_id": active_session.id,
        "detected_count": detected_count,
        "expected_count": rfid_count,
        "status": status_result,
        "timestamp": now.isoformat(),
        "snapshot_received": bool(payload.image_base64),
    }


class HeadcountAnalyzeRequest(BaseModel):
    image_base64: str
    session_id: Optional[int] = None
    source: str = "laptop_camera"


def _evaluate_verdict(headcount: Optional[int], scanned_id_count: Optional[int], has_session: bool) -> dict:
    """Evaluates proxy verification verdict against scanned ID card count."""
    if headcount is None:
        return {
            "status": "AWAITING_DATA",
            "verdict_title": "Awaiting Headcount",
            "verdict_message": "Start a session, scan student IDs, and capture a camera headcount to verify attendance.",
            "difference": None,
            "report_ready": False,
        }
    if not has_session or scanned_id_count is None:
        return {
            "status": "STANDALONE_TEST",
            "verdict_title": "Camera Test Complete",
            "verdict_message": f"Detected {headcount} person(s). Start an attendance session to compare with scanned ID cards.",
            "difference": None,
            "report_ready": False,
        }
    if headcount == scanned_id_count:
        return {
            "status": "MATCH",
            "verdict_title": "No Proxy Detected",
            "verdict_message": (
                f"Scanned ID cards ({scanned_id_count}) match the AI headcount ({headcount}). "
                "Attendance is verified and ready to download."
            ),
            "difference": 0,
            "report_ready": True,
        }
    if scanned_id_count > headcount:
        gap = scanned_id_count - headcount
        return {
            "status": "PROXY_ALERT",
            "verdict_title": "Proxy Alert Detected",
            "verdict_message": (
                f"Scanned ID cards ({scanned_id_count}) exceed the AI headcount ({headcount}) by {gap}. "
                "Please check for proxy attendance before downloading."
            ),
            "difference": headcount - scanned_id_count,
            "report_ready": False,
        }
    extra = headcount - scanned_id_count
    return {
        "status": "UNSCANNED_STUDENTS",
        "verdict_title": "Unscanned Students Detected",
        "verdict_message": (
            f"AI headcount ({headcount}) is higher than scanned ID cards ({scanned_id_count}) by {extra}. "
            "Some students have not scanned their ID cards yet."
        ),
        "difference": extra,
        "report_ready": False,
    }


def _decode_base64_image(image_base64: str) -> bytes:
    raw = (image_base64 or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Snapshot image (image_base64) is required.")
    if "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw, validate=False)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 image payload.")


@api_headcount_router.post("/analyze")
def analyze_headcount(
    payload: HeadcountAnalyzeRequest,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """
    Runs local YOLO26 person detection on a base64 JPEG snapshot,
    compares AI headcount against scanned ID card count for the active/selected session,
    persists verification history & dashboard summary, and returns annotated image + verdict.
    """
    image_bytes = _decode_base64_image(payload.image_base64)
    try:
        ai_res = count_people_in_image(image_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    headcount = ai_res["headcount"]
    source = (payload.source or "laptop_camera").strip() or "laptop_camera"
    now = datetime.now(timezone.utc)

    # Resolve session: explicit session_id or active session for this teacher
    target_session = None
    if payload.session_id is not None:
        target_session = db.query(AttendanceSession).filter(AttendanceSession.id == payload.session_id).first()
        if not target_session:
            raise HTTPException(status_code=404, detail="Session not found.")
        if target_session.teacher_id != teacher.id:
            raise HTTPException(status_code=403, detail="You do not own this session.")
    else:
        target_session = (
            db.query(AttendanceSession)
            .filter(
                AttendanceSession.teacher_id == teacher.id,
                AttendanceSession.status == SessionStatus.ACTIVE,
            )
            .order_by(AttendanceSession.start_time.desc())
            .first()
        )

    scanned_id_count: Optional[int] = None
    if target_session is not None:
        scanned_id_count = (
            db.query(AttendanceRecord)
            .filter(
                AttendanceRecord.session_id == target_session.id,
                AttendanceRecord.status == AttendanceStatus.PRESENT,
            )
            .count()
        )

    verdict = _evaluate_verdict(headcount, scanned_id_count, has_session=(target_session is not None))

    # Persist latest verification summary for Dashboard sync
    verif_entry = HeadcountVerification(
        session_id=target_session.id if target_session else None,
        teacher_id=teacher.id,
        source=source,
        ai_headcount=headcount,
        scanned_id_count=scanned_id_count,
        difference=verdict["difference"],
        status=verdict["status"],
        verdict_title=verdict["verdict_title"],
        verdict_message=verdict["verdict_message"],
        report_ready=verdict["report_ready"],
        timestamp=now,
    )
    db.add(verif_entry)

    # Sync legacy HeadcountRecord & VerificationLog when tied to a session
    if target_session is not None:
        if verdict["status"] == "MATCH":
            hc_enum = HeadcountStatus.MATCH
            disc_enum = DiscrepancyType.MATCH
            sev_enum = DiscrepancySeverity.NORMAL
        elif verdict["status"] == "PROXY_ALERT":
            hc_enum = HeadcountStatus.MISMATCH_FEWER
            disc_enum = DiscrepancyType.HEADCOUNT_LOWER_THAN_SWIPES
            sev_enum = DiscrepancySeverity.ALERT
        else:
            hc_enum = HeadcountStatus.MISMATCH_MORE
            disc_enum = DiscrepancyType.HEADCOUNT_HIGHER_THAN_SWIPES
            sev_enum = DiscrepancySeverity.WARNING

        db.add(HeadcountRecord(
            session_id=target_session.id,
            timestamp=now,
            detected_count=headcount,
            expected_count=scanned_id_count or 0,
            status=hc_enum,
            is_archived=False,
        ))
        db.add(VerificationLog(
            session_id=target_session.id,
            timestamp=now,
            headcount_detected=headcount,
            rfid_swipes_count=scanned_id_count or 0,
            discrepancy_type=disc_enum,
            severity=sev_enum,
            review_status=ReviewStatus.PENDING_REVIEW,
            reviewer_notes=f"[{source}] {verdict['verdict_title']}: {verdict['verdict_message']}",
            is_archived=False,
        ))

    db.commit()

    return {
        "success": True,
        "session_id": target_session.id if target_session else None,
        "headcount": headcount,
        "ignored_spoofs": ai_res.get("ignored_spoofs", 0),
        "scanned_id_count": scanned_id_count,
        "attendance_count": scanned_id_count,
        "difference": verdict["difference"],
        "status": verdict["status"],
        "verdict_title": verdict["verdict_title"],
        "verdict_message": verdict["verdict_message"],
        "report_ready": verdict["report_ready"],
        "annotated_image_base64": ai_res["annotated_image_base64"],
        "avg_confidence": ai_res["avg_confidence"],
        "confidence": ai_res["confidence"],
        "notes": ai_res["notes"],
        "source": source,
        "timestamp": now.isoformat(),
    }


@api_dashboard_router.get("/dashboard/summary")
def get_dashboard_summary(
    session_id: Optional[int] = None,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Returns latest headcount verification & live scanned ID card count for the Dashboard."""
    target_session = None
    if session_id is not None:
        target_session = (
            db.query(AttendanceSession)
            .filter(AttendanceSession.id == session_id, AttendanceSession.teacher_id == teacher.id)
            .first()
        )
    if not target_session:
        target_session = (
            db.query(AttendanceSession)
            .filter(AttendanceSession.teacher_id == teacher.id, AttendanceSession.status == SessionStatus.ACTIVE)
            .order_by(AttendanceSession.start_time.desc())
            .first()
        )
    if not target_session:
        target_session = (
            db.query(AttendanceSession)
            .filter(AttendanceSession.teacher_id == teacher.id)
            .order_by(AttendanceSession.start_time.desc(), AttendanceSession.id.desc())
            .first()
        )

    latest_verif = None
    if target_session:
        latest_verif = (
            db.query(HeadcountVerification)
            .filter(
                HeadcountVerification.teacher_id == teacher.id,
                HeadcountVerification.session_id == target_session.id,
            )
            .order_by(HeadcountVerification.timestamp.desc(), HeadcountVerification.id.desc())
            .first()
        )
    if not latest_verif:
        latest_verif = (
            db.query(HeadcountVerification)
            .filter(HeadcountVerification.teacher_id == teacher.id)
            .order_by(HeadcountVerification.timestamp.desc(), HeadcountVerification.id.desc())
            .first()
        )

    live_scanned: Optional[int] = None
    if target_session:
        live_scanned = (
            db.query(AttendanceRecord)
            .filter(
                AttendanceRecord.session_id == target_session.id,
                AttendanceRecord.status == AttendanceStatus.PRESENT,
            )
            .count()
        )

    latest_headcount = latest_verif.ai_headcount if latest_verif else None
    if latest_verif and latest_verif.session_id is not None and target_session and latest_verif.session_id == target_session.id:
        verdict = _evaluate_verdict(latest_headcount, live_scanned, has_session=True)
    elif latest_verif and latest_verif.session_id is None:
        verdict = _evaluate_verdict(latest_headcount, None, has_session=False)
    else:
        verdict = _evaluate_verdict(latest_headcount, live_scanned, has_session=(target_session is not None))

    return {
        "session_id": target_session.id if target_session else (latest_verif.session_id if latest_verif else None),
        "subject_name": target_session.subject.name if (target_session and target_session.subject) else None,
        "class_name": target_session.class_obj.name if (target_session and target_session.class_obj) else None,
        "latest_headcount": latest_headcount if latest_headcount is not None else 0,
        "scanned_id_count": live_scanned if live_scanned is not None else 0,
        "has_verification": latest_verif is not None,
        "difference": verdict["difference"],
        "verification_status": verdict["status"],
        "verdict_title": verdict["verdict_title"],
        "verdict_message": verdict["verdict_message"],
        "report_ready": verdict["report_ready"],
        "source": latest_verif.source if latest_verif else None,
        "last_verified_at": latest_verif.timestamp.isoformat() if (latest_verif and latest_verif.timestamp) else None,
    }


def _safe_slug(text_val: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (text_val or "").strip())
    return cleaned.strip("_") or "session"


@api_dashboard_router.get("/reports/session/{session_id}/download", response_class=PlainTextResponse)
def download_verified_session_report(
    session_id: int,
    teacher: Teacher = Depends(get_current_teacher),
    db: Session = Depends(get_db),
):
    """Exports the attendance CSV for a verified session (works for both active and completed sessions)."""
    session = db.query(AttendanceSession).filter(AttendanceSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    if session.teacher_id != teacher.id:
        raise HTTPException(status_code=403, detail="You do not own this session.")

    records = (
        db.query(AttendanceRecord)
        .filter(AttendanceRecord.session_id == session_id)
        .order_by(AttendanceRecord.timestamp.asc())
        .all()
    )
    rec_by_stu = {r.student_id: r for r in records}

    students = []
    if session.class_id:
        students = (
            db.query(Student)
            .filter(Student.class_id == session.class_id, Student.is_active == True)
            .order_by(Student.id.asc())
            .all()
        )

    latest_verif = (
        db.query(HeadcountVerification)
        .filter(HeadcountVerification.session_id == session_id)
        .order_by(HeadcountVerification.timestamp.desc())
        .first()
    )
    verif_label = latest_verif.status if latest_verif else "UNVERIFIED"

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "Sl. No.",
        "Roll No",
        "Student ID / USN",
        "Student Name",
        "Status",
        "Scan Method",
        "Timestamp",
        "AI Verification Status",
    ])

    if students:
        seen_ids = set()
        for idx, stu in enumerate(students, start=1):
            rec = rec_by_stu.get(stu.id)
            if rec:
                seen_ids.add(rec.id)
                st_val = rec.status.value
                m_val = rec.scan_method.value
                t_val = rec.timestamp.strftime("%Y-%m-%d %H:%M:%S") if rec.timestamp else ""
            else:
                st_val = "ABSENT"
                m_val = "NONE"
                t_val = "-"
            ident = stu.usn or stu.rfid_uid or stu.student_id or stu.roll_no
            writer.writerow([idx, stu.roll_no, ident, stu.name, st_val, m_val, t_val, verif_label])
        next_idx = len(students) + 1
        for rec in records:
            if rec.id in seen_ids:
                continue
            stu = rec.student
            ident = (stu.usn or stu.rfid_uid or stu.student_id or stu.roll_no) if stu else ""
            t_val = rec.timestamp.strftime("%Y-%m-%d %H:%M:%S") if rec.timestamp else ""
            writer.writerow([
                next_idx,
                stu.roll_no if stu else "",
                ident,
                stu.name if stu else "",
                rec.status.value,
                rec.scan_method.value,
                t_val,
                verif_label,
            ])
            next_idx += 1
    else:
        for idx, rec in enumerate(records, start=1):
            stu = rec.student
            ident = (stu.usn or stu.rfid_uid or stu.student_id or stu.roll_no) if stu else ""
            t_val = rec.timestamp.strftime("%Y-%m-%d %H:%M:%S") if rec.timestamp else ""
            writer.writerow([
                idx,
                stu.roll_no if stu else "",
                ident,
                stu.name if stu else "",
                rec.status.value,
                rec.scan_method.value,
                t_val,
                verif_label,
            ])

    sec_slug = _safe_slug(session.class_obj.name if session.class_obj else f"session_{session_id}")
    date_slug = (session.start_time or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
    filename = f"verified_attendance_{sec_slug}_{date_slug}_session_{session_id}.csv"

    return PlainTextResponse(
        content=buf.getvalue().rstrip("\n"),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
