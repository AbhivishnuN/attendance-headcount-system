import sys
import os
import csv
import argparse
from datetime import datetime, timedelta, timezone

# Add backend directory to sys.path so app modules can be imported
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.abspath(os.path.join(current_dir, "..", "backend"))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from sqlalchemy import inspect, text
from app.database.session import Base, engine, SessionLocal
from app.models import (
    RoleEnum,
    SessionStatus,
    AttendanceStatus,
    VerificationStatus,
    ScanMethod,
    CameraType,
    User,
    Student,
    Teacher,
    Class,
    Subject,
    Timetable,
    AttendanceSession,
    AttendanceRecord,
    TeacherSessionRecord,
    HeadcountTimerSetting,
)
from app.services.security import hash_password


def ensure_tables():
    """Ensure all database tables and optional columns exist."""
    print(" Ensuring database tables exist...")
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    if "students" in inspector.get_table_names():
        cols = {c["name"] for c in inspector.get_columns("students")}
        with engine.begin() as conn:
            if "usn" not in cols:
                conn.execute(text("ALTER TABLE students ADD COLUMN usn VARCHAR(50)"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_students_usn ON students (usn)"))
            if "rfid_uid" not in cols:
                conn.execute(text("ALTER TABLE students ADD COLUMN rfid_uid VARCHAR(50)"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_students_rfid_uid ON students (rfid_uid)"))


def seed_teachers_from_csv(db, csv_path: str):
    print(f" Importing teachers from CSV: {csv_path}")
    if not os.path.exists(csv_path):
        print(f"  Warning: CSV not found at {csv_path}")
        return []

    created_teachers = []
    with open(csv_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            emp_id = row.get("employee_id", "").strip()
            name = row.get("name", "").strip()
            dept = row.get("department", "").strip()
            email = row.get("email", "").strip() or f"{emp_id.lower()}@college.edu"
            password = row.get("password", "").strip() or "Teacher@123"

            if not emp_id or not name:
                continue

            # Check if user already exists
            user = db.query(User).filter(User.username == emp_id.lower()).first()
            if not user:
                user = User(
                    username=emp_id.lower(),
                    email=email,
                    hashed_password=hash_password(password),
                    role=RoleEnum.TEACHER,
                    is_active=True,
                )
                db.add(user)
                db.flush()

            # Check teacher profile
            teacher = db.query(Teacher).filter(Teacher.employee_id == emp_id).first()
            if not teacher:
                teacher = Teacher(
                    user_id=user.id,
                    employee_id=emp_id,
                    name=name,
                    department=dept,
                    is_active=True,
                )
                db.add(teacher)
                db.flush()
                created_teachers.append(teacher)

    db.commit()
    print(f"   Successfully processed {len(created_teachers)} new teachers.")
    return created_teachers


def seed_students_from_csv(db, csv_path: str):
    print(f" Importing students from CSV: {csv_path}")
    if not os.path.exists(csv_path):
        print(f"  Warning: CSV not found at {csv_path}")
        return []

    created_students = []
    with open(csv_path, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            roll_no = row.get("roll_no", "").strip()
            student_id = row.get("student_id", "").strip()
            name = row.get("name", "").strip()
            dept = row.get("department", "").strip()
            semester_str = row.get("semester", "6").strip()
            section = row.get("section", "A").strip()
            password = row.get("password", "").strip() or "Student@123"

            try:
                semester = int(semester_str)
            except ValueError:
                semester = 6

            if not roll_no or not student_id or not name:
                continue

            # Ensure class exists (e.g., "CSE-6A")
            class_name = f"{dept}-{semester}{section}"
            cls = (
                db.query(Class)
                .filter(
                    Class.department == dept,
                    Class.semester == semester,
                    Class.section == section,
                )
                .first()
            )
            if not cls:
                cls = Class(
                    name=class_name,
                    department=dept,
                    semester=semester,
                    section=section,
                    is_active=True,
                )
                db.add(cls)
                db.flush()

            # Ensure user account exists
            user = db.query(User).filter(User.username == roll_no.lower()).first()
            if not user:
                user = User(
                    username=roll_no.lower(),
                    email=f"{roll_no.lower()}@college.edu",
                    hashed_password=hash_password(password),
                    role=RoleEnum.STUDENT,
                    is_active=True,
                )
                db.add(user)
                db.flush()

            # Ensure student profile exists
            student = db.query(Student).filter(Student.roll_no == roll_no).first()
            if not student:
                student = Student(
                    user_id=user.id,
                    roll_no=roll_no,
                    student_id=student_id,
                    name=name,
                    department=dept,
                    semester=semester,
                    section=section,
                    class_id=cls.id,
                    is_active=True,
                )
                db.add(student)
                db.flush()
                created_students.append(student)

    db.commit()
    print(f"   Successfully processed {len(created_students)} new students.")
    return created_students


CSE_A_STUDENTS = [
    "Mr. ANIRUDDH M",
    "Mrs. ANKITA",
    "Mrs. ASHA MOHAN DODDAGOUDRA",
    "Mr. ATHISH SRINIVAS",
    "Mr. B G CHANDRASHEKAR",
    "Mrs. RACHANA B",
    "Mr. ABHEESHT KRISHNA PRASAD SHARMA",
    "Mr. ABHIVISHNU N",
    "Mrs. AISHWARYA B",
    "Mrs. AISHWARYA FAKKIRAPPA TALWAR",
    "Mrs. AISHWARYA M GOWDA",
    "Mr. AJAY MAHADEV NAROTE",
    "Mr. AKASH GADI",
    "Mr. AKASHA",
    "Mr. AKBAR H KADURU",
    "Mr. AKUL P YADAV",
    "Mr. ALAMURU SARATH KUMAR REDDY",
    "Mrs. AMULYA A",
    "Mrs. AMULYA DIVAKAR",
    "Mrs. AMULYA G",
    "Mrs. ANANYA S",
    "Mrs. ANANYA Y K",
    "Mrs. ANJALI D S",
    "Mrs. APEKSHA N",
    "Mr. ARYAN SAGAR SETTY",
    "Mr. AVANEESH K",
    "Mrs. B H VACHANASREE",
    "Mr. KAUTILYA N P",
    "Mrs. A MANASA",
    "Mrs. A PRAKRUTI REDDY",
    "Mrs. AADYA M",
    "Mr. ABHAY GAGAN BEERALA",
    "Mr. ABHISHEK PRIYA S",
    "Mrs. ADHVI H C",
    "Mrs. ADITHI M",
    "Mr. ADITYA MANOHAR",
    "Mrs. AISHWARYA KAMAL",
    "Mr. AKHILESH K",
    "Mr. AMIT KASHYAP",
    "Mr. ANANTH JANAMATTI",
    "Mrs. ANANYA V M",
    "Mr. ANIRUDH M V",
    "Mr. ANISH M S",
    "Mr. ANISH S KUMAR",
    "Mrs. ANITA TONY POOVATHINGAL",
    "Mrs. ANNAPOORNA N",
    "Mr. PRATHAM H S",
    "Mrs. SHREYA R",
    "Mr. VAIBHAV S GOWDA",
]


def seed_cse_a_students(db):
    """Idempotently seed the 49 students belonging to section CSE A."""
    print(" Seeding CSE A (49 students)...")
    cse_a_cls = db.query(Class).filter(Class.name == "CSE A").first()
    if not cse_a_cls:
        cse_a_cls = Class(name="CSE A", department="CSE", semester=3, section="A", is_active=True)
        db.add(cse_a_cls)
        db.flush()

    # Keep placeholder demo login student separate from the 49 official CSE A roster
    demo_stu = db.query(Student).filter(Student.roll_no == "vvce25cse0354").first()
    if demo_stu and demo_stu.class_id == cse_a_cls.id:
        legacy_cls = db.query(Class).filter(Class.name == "CSE-6A").first()
        if legacy_cls:
            demo_stu.class_id = legacy_cls.id

    default_pw_hash = hash_password("student")
    added_count = 0

    for idx, full_name in enumerate(CSE_A_STUDENTS, start=1):
        # Check if already seeded under CSE A to avoid duplicates
        existing = (
            db.query(Student)
            .filter(Student.class_id == cse_a_cls.id, Student.name == full_name)
            .first()
        )
        if existing:
            continue

        roll_key = f"CSEA-{idx:02d}"
        username = f"csea_{idx:02d}"
        card_placeholder = f"UNMAPPED-CSEA-{idx:02d}"

        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                email=f"{username}@vvce.ac.in",
                hashed_password=default_pw_hash,
                role=RoleEnum.STUDENT,
                is_active=True,
            )
            db.add(user)
            db.flush()

        # Also check if a student with this roll_no/user_id exists
        existing_by_roll = db.query(Student).filter(
            (Student.roll_no == roll_key) | (Student.user_id == user.id)
        ).first()
        if existing_by_roll:
            continue

        student = Student(
            user_id=user.id,
            roll_no=roll_key,
            student_id=card_placeholder,
            usn=None,
            rfid_uid=None,
            name=full_name,
            department="CSE",
            semester=3,
            section="A",
            class_id=cse_a_cls.id,
            is_active=True,
        )
        db.add(student)
        added_count += 1

    db.commit()
    total_cse_a = db.query(Student).filter(Student.class_id == cse_a_cls.id, Student.is_active == True).count()
    print(f"   Added {added_count} new CSE A students. Total active in CSE A: {total_cse_a}.")


def seed_subjects_and_timetable(db):
    print(" Seeding default subjects and timetable...")
    # Default Classes (CSE A through CSE L)
    default_classes = [
        ("CSE A", "A"),
        ("CSE B", "B"),
        ("CSE C", "C"),
        ("CSE D", "D"),
        ("CSE E", "E"),
        ("CSE F", "F"),
        ("CSE G", "G"),
        ("CSE H", "H"),
        ("CSE I", "I"),
        ("CSE J", "J"),
        ("CSE K", "K"),
        ("CSE L", "L"),
    ]
    for name, sec in default_classes:
        c = db.query(Class).filter(Class.name == name).first()
        if not c:
            c = Class(name=name, department="CSE", semester=3, section=sec, is_active=True)
            db.add(c)

    subjects_data = [
        ("1BITMA301", "Mathematics-III for IT Stream", "CSE", 3),
        ("1BCSDS302", "Data Structures", "CSE", 3),
        ("1BCSOS303", "Operating System", "CSE", 3),
        ("1BCSCO304", "Computer Organization", "CSE", 3),
        ("1BCSDL305", "Data Structures Laboratory", "CSE", 3),
        ("1BCSEL306", "Embedded IoT Laboratory", "CSE", 3),
        ("1BCSOO307", "Object Oriented Programming with Java", "CSE", 3),
        ("1BUHVK308", "Universal Human Values", "CSE", 3),
        ("MNC1BNSSK301 / 1BNCCK301 / 1BPHEK301", "NSS / NCC / Physical Education (PE)", "CSE", 3),
        ("IBMADS301", "Additional Mathematics / Bridge Course", "CSE", 3),
        ("YOGA", "Yoga", "CSE", 3),
    ]

    for code, name, dept, sem in subjects_data:
        sub = db.query(Subject).filter(Subject.code == code).first()
        if not sub:
            sub = Subject(code=code, name=name, department=dept, semester=sem, is_active=True)
            db.add(sub)
    db.commit()

    teacher = db.query(Teacher).first()
    cls = db.query(Class).first()
    sub_iot = db.query(Subject).filter(Subject.code == "CS601").first()

    if teacher and cls and sub_iot:
        tt = db.query(Timetable).filter(
            Timetable.class_id == cls.id,
            Timetable.subject_id == sub_iot.id,
            Timetable.day_of_week == "Monday",
        ).first()
        if not tt:
            tt = Timetable(
                class_id=cls.id,
                subject_id=sub_iot.id,
                teacher_id=teacher.id,
                day_of_week="Monday",
                start_time="09:00",
                end_time="10:00",
                room_no="Lab-IoT-1",
                is_active=True,
            )
            db.add(tt)
            db.commit()
            print("   Timetable schedule configured.")


def seed_default_headcount_settings(db):
    print(" Configuring default Headcount & Camera settings...")
    setting = db.query(HeadcountTimerSetting).filter(HeadcountTimerSetting.session_id == None).first()
    if not setting:
        setting = HeadcountTimerSetting(
            session_id=None,
            interval_minutes=15,
            is_enabled=True,
            camera_source="0",  # Default laptop webcam
            camera_type=CameraType.WEBCAM,
        )
        db.add(setting)
        db.commit()
        print("   Headcount timer default created (Interval: 15 min, Camera: Webcam 0).")


def seed_sample_sessions_and_attendance(db):
    print(" Creating initial sample attendance sessions for immediate testing...")
    teacher = db.query(Teacher).first()
    cls = db.query(Class).first()
    sub = db.query(Subject).filter(Subject.code == "CS601").first()
    students = db.query(Student).filter(Student.class_id == cls.id).all() if cls else []

    if not (teacher and cls and sub and students):
        print("  Skipping sample session creation: missing dependencies.")
        return

    # 1. Past completed session (Yesterday)
    past_start = datetime.now(timezone.utc) - timedelta(days=1, hours=2)
    past_end = past_start + timedelta(hours=1)
    past_session = db.query(AttendanceSession).filter(
        AttendanceSession.teacher_id == teacher.id,
        AttendanceSession.status == SessionStatus.COMPLETED
    ).first()

    if not past_session:
        past_session = AttendanceSession(
            class_id=cls.id,
            subject_id=sub.id,
            teacher_id=teacher.id,
            start_time=past_start,
            end_time=past_end,
            status=SessionStatus.COMPLETED,
            room_no="Lab-IoT-1",
            is_archived=False,
            created_at=past_start,
        )
        db.add(past_session)
        db.flush()

        # Teacher record for past session
        t_record = TeacherSessionRecord(
            session_id=past_session.id,
            teacher_id=teacher.id,
            check_in_time=past_start,
            check_out_time=past_end,
            is_archived=False,
            created_at=past_start,
        )
        db.add(t_record)

        # Mark first 80% students present, rest absent
        for idx, student in enumerate(students):
            is_present = idx < int(len(students) * 0.8)
            status = AttendanceStatus.PRESENT if is_present else AttendanceStatus.ABSENT
            rec = AttendanceRecord(
                session_id=past_session.id,
                student_id=student.id,
                timestamp=past_start + timedelta(minutes=idx * 2),
                status=status,
                verification_status=VerificationStatus.VERIFIED if is_present else VerificationStatus.PENDING,
                scan_method=ScanMethod.RFID_CARD if is_present else ScanMethod.MANUAL_OVERRIDE,
                is_archived=False,
                created_at=past_start,
            )
            db.add(rec)
        db.commit()
        print("   Created completed sample session with realistic student attendance records.")

    # 2. Active Session for live testing
    active_session = db.query(AttendanceSession).filter(
        AttendanceSession.teacher_id == teacher.id,
        AttendanceSession.status == SessionStatus.ACTIVE
    ).first()

    if not active_session:
        now = datetime.now(timezone.utc)
        active_session = AttendanceSession(
            class_id=cls.id,
            subject_id=sub.id,
            teacher_id=teacher.id,
            start_time=now,
            status=SessionStatus.ACTIVE,
            room_no="Lab-IoT-1",
            is_archived=False,
        )
        db.add(active_session)
        db.flush()

        t_record = TeacherSessionRecord(
            session_id=active_session.id,
            teacher_id=teacher.id,
            check_in_time=now,
            is_archived=False,
        )
        db.add(t_record)

        # Pre-seed 3 scanned students in this active session
        for i in range(min(3, len(students))):
            rec = AttendanceRecord(
                session_id=active_session.id,
                student_id=students[i].id,
                timestamp=now + timedelta(seconds=i * 15),
                status=AttendanceStatus.PRESENT,
                verification_status=VerificationStatus.VERIFIED,
                scan_method=ScanMethod.RFID_CARD,
                is_archived=False,
            )
            db.add(rec)
        db.commit()
        print(f"   Created LIVE Active Session ID #{active_session.id} ready for instant scanning!")


def print_summary(db):
    print("\n" + "=" * 65)
    print(" DATABASE SEEDING COMPLETED SUCCESSFULLY!")
    print("=" * 65)
    
    teachers = db.query(Teacher).all()
    students = db.query(Student).all()
    classes = db.query(Class).all()
    subjects = db.query(Subject).all()
    sessions = db.query(AttendanceSession).all()

    print(f" Total Classes:    {len(classes)}")
    print(f" Total Subjects:   {len(subjects)}")
    print(f" Total Teachers:   {len(teachers)}")
    print(f" Total Students:   {len(students)}")
    print(f" Total Sessions:   {len(sessions)}")
    
    print("\n SAMPLE LOGIN CREDENTIALS:")
    print("-" * 65)
    if teachers:
        t = teachers[0]
        print(f" [TEACHER] Username: {t.employee_id.lower()} | Password: Teacher@123")
        print(f"            Name:     {t.name} ({t.employee_id})")
    if students:
        s = students[0]
        print(f" [STUDENT] Username: {s.roll_no.lower()}     | Password: Student@123")
        print(f"            Name:     {s.name} ({s.roll_no})")
        print(f"            RFID ID:  {s.student_id}")
    print("=" * 65 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Seed Database for Smart Attendance Management System")
    parser.add_argument("--students-csv", default=os.path.join(current_dir, "students_sample.csv"), help="Path to students CSV file")
    parser.add_argument("--teachers-csv", default=os.path.join(current_dir, "teachers_sample.csv"), help="Path to teachers CSV file")
    parser.add_argument("--with-sample-sessions", action="store_true", help="Also create sample test sessions/attendance")
    args = parser.parse_args()

    ensure_tables()
    db = SessionLocal()
    try:
        seed_teachers_from_csv(db, args.teachers_csv)
        seed_students_from_csv(db, args.students_csv)
        seed_subjects_and_timetable(db)
        seed_cse_a_students(db)
        seed_default_headcount_settings(db)
        if args.with_sample_sessions:
            seed_sample_sessions_and_attendance(db)
        print_summary(db)
    finally:
        db.close()


if __name__ == "__main__":
    main()
