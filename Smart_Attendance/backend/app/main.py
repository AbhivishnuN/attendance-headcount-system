from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text
from app.database.session import Base, engine
import app.models  # Ensures all models are registered

# Import routers
from app.routers import auth, student, teacher, camera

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

# Enable CORS for Vite React frontend and local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Routers
app.include_router(auth.router)
app.include_router(student.router)
app.include_router(teacher.router)
app.include_router(camera.router)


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
    return {"status": "healthy", "database": "connected"}
