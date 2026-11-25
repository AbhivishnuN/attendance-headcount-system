import os
import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.database.session import SessionLocal
from app.models.models import User, Teacher, Student, Class, RoleEnum
from app.services.security import hash_password

def seed_supabase_demo_users():
    db = SessionLocal()
    try:
        # 1. Teacher vv34
        u_teacher = db.query(User).filter(User.username == "vv34").first()
        if not u_teacher:
            u_teacher = User(
                username="vv34",
                email="vv34@faculty.vvce.internal",
                hashed_password=hash_password("Teacher@123"),
                role=RoleEnum.TEACHER,
                is_active=True
            )
            db.add(u_teacher)
            db.flush()

            t_obj = Teacher(
                user_id=u_teacher.id,
                employee_id="vv34",
                name="Prof. VVCE Faculty",
                department="CSE"
            )
            db.add(t_obj)
            print("Added Teacher vv34")
        else:
            print("Teacher vv34 already exists")

        # 2. Student vvce25cse0354
        u_student = db.query(User).filter(User.username == "vvce25cse0354").first()
        if not u_student:
            u_student = User(
                username="vvce25cse0354",
                email="vvce25cse0354@vvce.ac.in",
                hashed_password=hash_password("student"),
                role=RoleEnum.STUDENT,
                is_active=True
            )
            db.add(u_student)
            db.flush()

            c_obj = db.query(Class).filter(Class.name == "CSE A").first()
            class_id = c_obj.id if c_obj else 2

            s_obj = Student(
                user_id=u_student.id,
                roll_no="vvce25cse0354",
                student_id="STU-RFID-0354",
                name="VVCE Student",
                department="CSE",
                semester=3,
                section="A",
                class_id=class_id,
                is_active=True
            )
            db.add(s_obj)
            print("Added Student vvce25cse0354")
        else:
            u_student.hashed_password = hash_password("student")
            print("Updated student password to 'student'")

        db.commit()
        print("Users successfully seeded in DB!")
    finally:
        db.close()

if __name__ == "__main__":
    seed_supabase_demo_users()
