from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, inspect, text
from app.database.session import Base, engine, SessionLocal
import app.models  # Ensures all models are registered
from app.models import User, Teacher, Student, Class, Subject, RoleEnum
from app.services.security import hash_password

# Import routers
from app.routers import auth, student, teacher, camera, hardware

# Create tables in the database automatically
Base.metadata.create_all(bind=engine)


def ensure_student_schema_columns():
    """Add optional/nullable usn and rfid_uid columns on existing SQLite DBs."""
    try:
        inspector = inspect(engine)
        if "students" not in inspector.get_table_names():
            return
        existing_cols = {col["name"] for col in inspector.get_columns("students")}
        with engine.begin() as conn:
            if "usn" not in existing_cols:
                conn.execute(text("ALTER TABLE students ADD COLUMN usn VARCHAR(50)"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_students_usn ON students (usn)"))
            if "rfid_uid" not in existing_cols:
                conn.execute(text("ALTER TABLE students ADD COLUMN rfid_uid VARCHAR(50)"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_students_rfid_uid ON students (rfid_uid)"))
    except Exception as exc:
        print(f"Schema migration notice: {exc}")


ensure_student_schema_columns()

app = FastAPI(
    title="Smart Attendance Management API",
    description="Backend API for Smart Attendance with AI Headcount Verification and Proxy Detection",
    version="1.0.0",
)

# Enable CORS for Vercel production, preview deployments, and local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Ensure unhandled exceptions still return JSON with CORS headers."""
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {str(exc)}"},
        headers={"Access-Control-Allow-Origin": "*"},
    )

# Include Routers
app.include_router(auth.router)
app.include_router(student.router)
app.include_router(teacher.router)
app.include_router(camera.router)
app.include_router(camera.api_headcount_router)
app.include_router(camera.api_dashboard_router)
app.include_router(hardware.router)


@app.get("/")
def root():
    return {
        "status": "online",
        "system": "Smart Attendance Management System",
        "version": "1.0.0",
        "docs_url": "/docs"
    }


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.on_event("startup")
def bootstrap_master_data_if_empty():
    """On a fresh deployment DB, seed demo accounts, classes (CSE A-L), and subjects."""
    db = SessionLocal()
    try:
        if db.query(Teacher).count() == 0:
            u_tch = db.query(User).filter(User.username == "vv34").first()
            if not u_tch:
                u_tch = User(
                    username="vv34",
                    email="vv34@faculty.vvce.internal",
                    hashed_password=hash_password("Teacher@123"),
                    role=RoleEnum.TEACHER,
                    is_active=True,
                )
                db.add(u_tch)
                db.flush()
            db.add(Teacher(user_id=u_tch.id, employee_id="vv34", name="Prof. VVCE Faculty", department="CSE", is_active=True))

        for sec in ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L"]:
            cname = f"CSE {sec}"
            if not db.query(Class).filter(Class.name == cname).first():
                db.add(Class(name=cname, department="CSE", semester=3, section=sec, is_active=True))

        default_subjects = [
            ("1BITMA301", "Mathematics-III for IT Stream"),
            ("1BCSDS302", "Data Structures"),
            ("1BCSOS303", "Operating System"),
            ("1BCSCO304", "Computer Organization"),
            ("1BCSDL305", "Data Structures Laboratory"),
            ("1BCSEL306", "Embedded IoT Laboratory"),
            ("1BCSOO307", "Object Oriented Programming with Java"),
            ("1BUHVK308", "Universal Human Values"),
            ("MNC1BNSSK301 / 1BNCCK301 / 1BPHEK301", "NSS / NCC / Physical Education (PE)"),
            ("IBMADS301", "Additional Mathematics / Bridge Course"),
            ("YOGA", "Yoga"),
        ]
        for code, name in default_subjects:
            if not db.query(Subject).filter(Subject.code == code).first():
                db.add(Subject(code=code, name=name, department="CSE", semester=3, is_active=True))

        db.flush()
        if db.query(Student).filter(Student.roll_no == "vvce25cse0354").first() is None:
            u_stu = db.query(User).filter(User.username == "vvce25cse0354").first()
            if not u_stu:
                u_stu = User(
                    username="vvce25cse0354",
                    email="vvce25cse0354@vvce.ac.in",
                    hashed_password=hash_password("student"),
                    role=RoleEnum.STUDENT,
                    is_active=True,
                )
                db.add(u_stu)
                db.flush()
            cse_a = db.query(Class).filter(Class.name == "CSE A").first()
            db.add(Student(
                user_id=u_stu.id,
                roll_no="vvce25cse0354",
                student_id="STU-RFID-0354",
                name="VVCE Student",
                department="CSE",
                semester=3,
                section="A",
                class_id=cse_a.id if cse_a else None,
                is_active=True,
            ))

        db.flush()
        seed_demo_rfid_students(db, commit=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        print(f"Bootstrap notice: {exc}")
    finally:
        db.close()


def seed_demo_rfid_students(db, commit: bool = True):
    """
    Idempotently ensures the two hardware RFID demo cards (144B69E7, 109DFB5C)
    are mapped to CSE A students ('AbhiVishnu N' and 'B G chandrashekar')
    without creating duplicate rows on repeated restarts.
    """
    cse_a = db.query(Class).filter(Class.name == "CSE A").first()
    if not cse_a:
        cse_a = Class(name="CSE A", department="CSE", semester=3, section="A", is_active=True)
        db.add(cse_a)
        db.flush()

    demo_cards = [
        {
            "name": "AbhiVishnu N",
            "legacy_names": ("Mr. ABHIVISHNU N", "AbhiVishnu N", "Vishnu"),
            "rfid_uid": "144B69E7",
            "roll_no": "CSEA-08",
            "username": "csea_08",
            "card_placeholder": "UNMAPPED-CSEA-08",
        },
        {
            "name": "B G chandrashekar",
            "legacy_names": ("Mr. B G CHANDRASHEKAR", "B G chandrashekar", "Chandru"),
            "rfid_uid": "109DFB5C",
            "roll_no": "CSEA-05",
            "username": "csea_05",
            "card_placeholder": "UNMAPPED-CSEA-05",
        },
    ]

    default_pw_hash = hash_password("student")
    for entry in demo_cards:
        clean_uid = "".join(entry["rfid_uid"].split()).upper()

        student = (
            db.query(Student)
            .filter(
                Student.rfid_uid.isnot(None),
                func.upper(func.replace(Student.rfid_uid, " ", "")) == clean_uid,
            )
            .first()
        )
        if not student:
            student = db.query(Student).filter(Student.roll_no == entry["roll_no"]).first()
        if not student:
            student = db.query(Student).filter(Student.name.in_(entry["legacy_names"])).first()

        if student:
            student.name = entry["name"]
            student.rfid_uid = clean_uid
            student.is_active = True
            if student.class_id is None and cse_a:
                student.class_id = cse_a.id
            continue

        user = db.query(User).filter(User.username == entry["username"]).first()
        if not user:
            user = User(
                username=entry["username"],
                email=f"{entry['username']}@vvce.ac.in",
                hashed_password=default_pw_hash,
                role=RoleEnum.STUDENT,
                is_active=True,
            )
            db.add(user)
            db.flush()

        existing_by_user = db.query(Student).filter(Student.user_id == user.id).first()
        if existing_by_user:
            existing_by_user.name = entry["name"]
            existing_by_user.rfid_uid = clean_uid
            existing_by_user.is_active = True
            if existing_by_user.class_id is None and cse_a:
                existing_by_user.class_id = cse_a.id
            continue

        db.add(Student(
            user_id=user.id,
            roll_no=entry["roll_no"],
            student_id=entry["card_placeholder"],
            usn=None,
            rfid_uid=clean_uid,
            name=entry["name"],
            department="CSE",
            semester=3,
            section="A",
            class_id=cse_a.id if cse_a else None,
            is_active=True,
        ))

    if commit:
        db.commit()
