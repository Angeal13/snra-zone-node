# zone_node/app/models.py
"""
Zone node local database — SQLite.
Grades stored as numeric (0-10) with Spanish label computed on save.
Every cross-zone request is logged here (audit trail).
"""
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# ── Spanish grade scale ────────────────────────────────────────
GRADE_SCALE = [
    (9.0, 10.0, "Sobresaliente"),
    (7.0,  9.0, "Notable"),
    (6.0,  7.0, "Bien"),
    (5.0,  6.0, "Suficiente"),
    (0.0,  5.0, "Insuficiente"),
]

def spanish_label(score):
    if score is None:
        return None
    for low, high, label in GRADE_SCALE:
        if low <= score <= high:
            return label
    return "Insuficiente"

def is_passing(score):
    return score is not None and score >= 5.0


# ── Zone registry (peer nodes) ─────────────────────────────────
class ZoneRegistry(db.Model):
    """
    Known peer zone nodes. Used for cross-zone transfer requests.
    Each entry holds the peer's endpoint and its expected TLS cert fingerprint.
    [SECURITY PARTNER]: populate cert_fingerprint after issuing certs from
    the Ministry CA. Verify fingerprint on every mTLS handshake.
    """
    __tablename__ = 'zone_registry'
    id              = db.Column(db.Integer, primary_key=True)
    zone_code       = db.Column(db.String(10), unique=True, nullable=False)
    zone_name       = db.Column(db.String(100), nullable=False)
    api_endpoint    = db.Column(db.String(255), nullable=False)
    # mTLS: SHA-256 fingerprint of the peer's certificate
    # [SECURITY PARTNER]: set this from the Ministry-issued cert
    cert_fingerprint = db.Column(db.String(128))
    is_active       = db.Column(db.Boolean, default=True)
    last_contact_at = db.Column(db.DateTime)
    registered_at   = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'zone_code':  self.zone_code,
            'zone_name':  self.zone_name,
            'endpoint':   self.api_endpoint,
            'is_active':  self.is_active,
            'last_contact': self.last_contact_at.isoformat() if self.last_contact_at else None,
        }


# ── Cross-zone request audit log ──────────────────────────────
class TransferRequestLog(db.Model):
    """
    Immutable log of every cross-zone record request — inbound and outbound.
    This is the tamper-evident audit trail for grade fraud detection.
    Both the requesting zone AND the origin zone log every request.
    [SECURITY PARTNER]: Consider appending to a WORM log or external syslog.
    """
    __tablename__ = 'transfer_request_log'
    id               = db.Column(db.Integer, primary_key=True)
    request_id       = db.Column(db.String(40), unique=True, nullable=False)
    # inbound = we received a request | outbound = we sent a request
    direction        = db.Column(db.String(10), nullable=False)
    requesting_zone  = db.Column(db.String(10), nullable=False)
    origin_zone      = db.Column(db.String(10), nullable=False)
    student_national_id = db.Column(db.String(30), nullable=False)
    # Which school official triggered it (on the requesting side)
    requested_by_user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    requested_by_name    = db.Column(db.String(150))
    school_name          = db.Column(db.String(200))
    # Result
    status           = db.Column(db.String(20), default='pending')
    # pending / fulfilled / rejected / not_found / auth_failed
    rejection_reason = db.Column(db.Text)
    # mTLS verification result
    mtls_verified    = db.Column(db.Boolean, default=False)
    cert_fingerprint_seen = db.Column(db.String(128))
    # Timestamps
    requested_at     = db.Column(db.DateTime, default=datetime.utcnow)
    fulfilled_at     = db.Column(db.DateTime)

    def to_dict(self):
        return {
            'request_id':       self.request_id,
            'direction':        self.direction,
            'requesting_zone':  self.requesting_zone,
            'origin_zone':      self.origin_zone,
            'student_id':       self.student_national_id,
            'requested_by':     self.requested_by_name,
            'school':           self.school_name,
            'status':           self.status,
            'mtls_verified':    self.mtls_verified,
            'requested_at':     self.requested_at.isoformat() if self.requested_at else None,
            'fulfilled_at':     self.fulfilled_at.isoformat() if self.fulfilled_at else None,
        }


# ── Users ──────────────────────────────────────────────────────
class LocalUser(db.Model):
    __tablename__ = 'users'
    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(80), unique=True, nullable=False)
    email         = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name     = db.Column(db.String(150), nullable=False)
    # Roles: zone_admin / grade_staff / school_viewer
    role          = db.Column(db.String(30), nullable=False, default='school_viewer')
    school_id     = db.Column(db.Integer, db.ForeignKey('schools.id'))
    is_active     = db.Column(db.Boolean, default=True)
    last_login_at = db.Column(db.DateTime)
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)

    school        = db.relationship('LocalSchool', back_populates='staff')

    def set_password(self, password):
        from werkzeug.security import generate_password_hash
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        from werkzeug.security import check_password_hash
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            'id':        self.id,
            'username':  self.username,
            'full_name': self.full_name,
            'role':      self.role,
            'school_id': self.school_id,
            'is_active': self.is_active,
        }


# ── Schools ────────────────────────────────────────────────────
class LocalSchool(db.Model):
    __tablename__ = 'schools'
    id              = db.Column(db.Integer, primary_key=True)
    school_code     = db.Column(db.String(30), unique=True, nullable=False)
    name            = db.Column(db.String(200), nullable=False)
    address         = db.Column(db.String(255))
    phone           = db.Column(db.String(30))
    email           = db.Column(db.String(150))
    principal       = db.Column(db.String(150))
    levels_offered  = db.Column(db.String(100), default='primaria,secundaria,bachillerato')
    is_active       = db.Column(db.Boolean, default=True)

    staff           = db.relationship('LocalUser', back_populates='school', lazy='dynamic')
    enrollments     = db.relationship('LocalEnrollment', back_populates='school', lazy='dynamic')

    def to_dict(self):
        return {
            'id':          self.id,
            'school_code': self.school_code,
            'name':        self.name,
            'address':     self.address,
            'principal':   self.principal,
        }


# ── Students ───────────────────────────────────────────────────
class LocalStudent(db.Model):
    __tablename__ = 'students'
    id              = db.Column(db.Integer, primary_key=True)
    national_id     = db.Column(db.String(30), unique=True, nullable=False, index=True)
    first_name      = db.Column(db.String(100), nullable=False)
    last_name       = db.Column(db.String(100), nullable=False)
    second_last_name = db.Column(db.String(100))   # Spanish: two apellidos
    middle_name     = db.Column(db.String(100))
    date_of_birth   = db.Column(db.Date, nullable=False)
    gender          = db.Column(db.String(10))
    nationality     = db.Column(db.String(50), default='Ecuatoguineana')
    birth_place     = db.Column(db.String(150))
    guardian_name   = db.Column(db.String(150))
    guardian_phone  = db.Column(db.String(30))
    home_address    = db.Column(db.String(255))
    photo_path      = db.Column(db.String(255))
    has_nee         = db.Column(db.Boolean, default=False)  # Necesidades Educativas Especiales
    nee_notes       = db.Column(db.Text)
    zone_code       = db.Column(db.String(10), nullable=False)  # origin zone
    is_active       = db.Column(db.Boolean, default=True)
    synced_to_central = db.Column(db.Boolean, default=False)
    registered_at   = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at      = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    enrollments     = db.relationship('LocalEnrollment', back_populates='student', lazy='dynamic')

    @property
    def full_name(self):
        parts = [self.first_name]
        if self.middle_name:
            parts.append(self.middle_name)
        parts.append(self.last_name)
        if self.second_last_name:
            parts.append(self.second_last_name)
        return ' '.join(parts)

    @property
    def age(self):
        today = datetime.today().date()
        dob   = self.date_of_birth
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    def to_dict(self, include_photo=False):
        d = {
            'id':               self.id,
            'national_id':      self.national_id,
            'full_name':        self.full_name,
            'first_name':       self.first_name,
            'middle_name':      self.middle_name,
            'last_name':        self.last_name,
            'second_last_name': self.second_last_name,
            'date_of_birth':    self.date_of_birth.isoformat() if self.date_of_birth else None,
            'gender':           self.gender,
            'nationality':      self.nationality,
            'birth_place':      self.birth_place,
            'guardian_name':    self.guardian_name,
            'zone_code':        self.zone_code,
            'has_nee':          self.has_nee,
            'registered_at':    self.registered_at.isoformat() if self.registered_at else None,
        }
        if include_photo:
            d['photo_path'] = self.photo_path
        return d


# ── Academic Year ──────────────────────────────────────────────
class LocalAcademicYear(db.Model):
    __tablename__ = 'academic_years'
    id          = db.Column(db.Integer, primary_key=True)
    label       = db.Column(db.String(20), nullable=False)   # e.g. "2024-2025"
    start_date  = db.Column(db.Date)
    end_date    = db.Column(db.Date)
    is_current  = db.Column(db.Boolean, default=False)

    enrollments = db.relationship('LocalEnrollment', back_populates='academic_year', lazy='dynamic')

    def to_dict(self):
        return {'id': self.id, 'label': self.label, 'is_current': self.is_current}


# ── Courses ────────────────────────────────────────────────────
class LocalCourse(db.Model):
    __tablename__ = 'courses'
    id               = db.Column(db.Integer, primary_key=True)
    school_id        = db.Column(db.Integer, db.ForeignKey('schools.id'), nullable=False)
    academic_year_id = db.Column(db.Integer, db.ForeignKey('academic_years.id'), nullable=False)
    name             = db.Column(db.String(150), nullable=False)   # e.g. "Matemáticas"
    code             = db.Column(db.String(30))
    education_level  = db.Column(db.String(30))  # primaria/secundaria/bachillerato
    grade_level      = db.Column(db.String(10))  # 1,2,3...6 / 1ESO,2ESO... / 1BACH,2BACH
    is_core          = db.Column(db.Boolean, default=True)
    order_index      = db.Column(db.Integer, default=0)  # display order on report card

    def to_dict(self):
        return {
            'id': self.id, 'name': self.name, 'code': self.code,
            'education_level': self.education_level, 'grade_level': self.grade_level,
        }


# ── Enrollment ─────────────────────────────────────────────────
enrollment_courses = db.Table(
    'enrollment_courses',
    db.Column('enrollment_id', db.Integer, db.ForeignKey('enrollments.id'), primary_key=True),
    db.Column('course_id',     db.Integer, db.ForeignKey('courses.id'),     primary_key=True),
)

class LocalEnrollment(db.Model):
    __tablename__ = 'enrollments'
    id               = db.Column(db.Integer, primary_key=True)
    student_id       = db.Column(db.Integer, db.ForeignKey('students.id'),       nullable=False)
    school_id        = db.Column(db.Integer, db.ForeignKey('schools.id'),        nullable=False)
    academic_year_id = db.Column(db.Integer, db.ForeignKey('academic_years.id'), nullable=False)
    grade_level      = db.Column(db.String(20), nullable=False)
    education_level  = db.Column(db.String(30), nullable=False)
    # Attendance
    days_present     = db.Column(db.Integer, default=0)
    days_absent      = db.Column(db.Integer, default=0)
    days_tardy       = db.Column(db.Integer, default=0)
    # Comportamiento: MB=Muy Bueno, B=Bueno, S=Suficiente, I=Insuficiente
    conduct_grade    = db.Column(db.String(5))
    conduct_label    = db.Column(db.String(30))
    # Decisión final: Promovido / Recuperación Junio / Recuperación Septiembre / Repetidor
    promotion_status = db.Column(db.String(40), default='Pendiente')
    status           = db.Column(db.String(20), default='active')
    synced_to_central = db.Column(db.Boolean, default=False)
    enrolled_at      = db.Column(db.DateTime, default=datetime.utcnow)

    student      = db.relationship('LocalStudent',      back_populates='enrollments')
    school       = db.relationship('LocalSchool',       back_populates='enrollments')
    academic_year = db.relationship('LocalAcademicYear', back_populates='enrollments')
    courses      = db.relationship('LocalCourse', secondary='enrollment_courses', lazy='dynamic')
    grades       = db.relationship('LocalGrade',  back_populates='enrollment',   lazy='dynamic')

    @property
    def attendance_rate(self):
        total = self.days_present + self.days_absent
        return round((self.days_present / total) * 100, 1) if total > 0 else None

    def to_dict(self):
        return {
            'id':              self.id,
            'student_id':      self.student_id,
            'school_id':       self.school_id,
            'academic_year_id':self.academic_year_id,
            'grade_level':     self.grade_level,
            'education_level': self.education_level,
            'days_present':    self.days_present,
            'days_absent':     self.days_absent,
            'attendance_rate': self.attendance_rate,
            'conduct_grade':   self.conduct_grade,
            'conduct_label':   self.conduct_label,
            'promotion_status':self.promotion_status,
            'status':          self.status,
        }


# ── Grades ─────────────────────────────────────────────────────
class LocalGrade(db.Model):
    """
    Grade for one student / one course / one trimester (or recovery).
    Stores: raw number, Spanish label, lock state.
    Period types: T1, T2, T3, JUNIO, SEPTIEMBRE, FINAL
    """
    __tablename__ = 'grades'
    id               = db.Column(db.Integer, primary_key=True)
    enrollment_id    = db.Column(db.Integer, db.ForeignKey('enrollments.id'), nullable=False)
    course_id        = db.Column(db.Integer, db.ForeignKey('courses.id'),     nullable=False)
    # Period: T1 / T2 / T3 / JUNIO / SEPTIEMBRE / FINAL
    period           = db.Column(db.String(15), nullable=False)
    # Raw numeric score (0.0 – 10.0)
    score            = db.Column(db.Float)
    # Spanish label — computed from score on save
    label            = db.Column(db.String(30))
    # Optional breakdown
    classwork_score  = db.Column(db.Float)
    exam_score       = db.Column(db.Float)
    teacher_comment  = db.Column(db.Text)
    is_passing       = db.Column(db.Boolean)
    is_locked        = db.Column(db.Boolean, default=False)
    entered_by       = db.Column(db.Integer, db.ForeignKey('users.id'))
    entered_at       = db.Column(db.DateTime, default=datetime.utcnow)
    modified_by      = db.Column(db.Integer, db.ForeignKey('users.id'))
    modified_at      = db.Column(db.DateTime)
    synced_to_central = db.Column(db.Boolean, default=False)

    enrollment = db.relationship('LocalEnrollment', back_populates='grades')

    def compute(self):
        """Compute label and passing from score. Call before every save."""
        if self.classwork_score is not None and self.exam_score is not None:
            self.score = round(self.classwork_score * 0.4 + self.exam_score * 0.6, 2)
        if self.score is not None:
            self.label      = spanish_label(self.score)
            self.is_passing = is_passing(self.score)

    def to_dict(self):
        return {
            'id':              self.id,
            'enrollment_id':   self.enrollment_id,
            'course_id':       self.course_id,
            'period':          self.period,
            'score':           self.score,
            'label':           self.label,
            'classwork_score': self.classwork_score,
            'exam_score':      self.exam_score,
            'teacher_comment': self.teacher_comment,
            'is_passing':      self.is_passing,
            'is_locked':       self.is_locked,
            'entered_at':      self.entered_at.isoformat() if self.entered_at else None,
        }


# ── Grade change audit log ─────────────────────────────────────
class GradeAuditLog(db.Model):
    """
    Immutable record of every grade change.
    Append-only — never delete from this table.
    """
    __tablename__ = 'grade_audit_log'
    id            = db.Column(db.Integer, primary_key=True)
    grade_id      = db.Column(db.Integer, db.ForeignKey('grades.id'), nullable=False)
    old_score     = db.Column(db.Float)
    new_score     = db.Column(db.Float)
    old_label     = db.Column(db.String(30))
    new_label     = db.Column(db.String(30))
    change_reason = db.Column(db.Text, nullable=False)
    changed_by    = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    changed_at    = db.Column(db.DateTime, default=datetime.utcnow)
    approved_by   = db.Column(db.Integer, db.ForeignKey('users.id'))

    def to_dict(self):
        return {
            'grade_id':      self.grade_id,
            'old_score':     self.old_score,
            'new_score':     self.new_score,
            'old_label':     self.old_label,
            'new_label':     self.new_label,
            'change_reason': self.change_reason,
            'changed_by':    self.changed_by,
            'changed_at':    self.changed_at.isoformat() if self.changed_at else None,
        }
