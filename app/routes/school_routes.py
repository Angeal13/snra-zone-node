# zone_node/app/routes/school_routes.py
"""
School-facing routes — READ ONLY.
school_viewer role only.

Endpoints:
  GET  /api/school/search          — search students (local first, cross-zone on request)
  POST /api/school/transfer-request — formally request cross-zone record
  GET  /api/school/student/<id>    — student detail
  GET  /api/school/report-card     — report card view (JSON)
  GET  /api/school/report-card/pdf — download PDF report card
  GET  /api/school/transfer-log    — view own school's transfer request history
"""
from flask import Blueprint, request, jsonify, g, send_file
from datetime import datetime, date
from io import BytesIO

from ..models import (db, LocalStudent, LocalEnrollment, LocalGrade, LocalCourse,
                       LocalAcademicYear, TransferRequestLog)
from ..services.transfer_service import request_student_record
from ..services.report_card_service import generate_report_card
from .auth_routes import login_required, role_required

school_bp = Blueprint('school', __name__, url_prefix='/api/school')


# ── Student search ─────────────────────────────────────────────
@school_bp.route('/search', methods=['GET'])
@role_required('school_viewer')
def search_student():
    """
    Search for a student.
    Tier 1: local zone registry (instant, no internet).
    If not found locally, returns found=False with cross_zone_available=True
    so the frontend can prompt the school official to request from another zone.
    """
    national_id = request.args.get('national_id', '').strip().upper()
    first_name  = request.args.get('first_name',  '').strip()
    last_name   = request.args.get('last_name',   '').strip()
    dob         = request.args.get('date_of_birth', '').strip()

    if not national_id and not (first_name and last_name and dob):
        return jsonify({'error': 'Provide national_id OR (first_name + last_name + date_of_birth)'}), 400

    # ── Tier 1: local search ───────────────────────────────────
    student = None

    if national_id:
        student = LocalStudent.query.filter_by(
            national_id=national_id, is_active=True
        ).first()

    if not student and first_name and last_name and dob:
        try:
            dob_date = date.fromisoformat(dob)
            # Search by both apellidos combinations
            students = LocalStudent.query.filter_by(
                first_name=first_name, is_active=True
            ).filter(
                LocalStudent.date_of_birth == dob_date
            ).all()
            # Match on last_name or second_last_name
            for s in students:
                if (s.last_name.lower() == last_name.lower() or
                   (s.second_last_name and s.second_last_name.lower() == last_name.lower())):
                    student = s
                    break
        except ValueError:
            return jsonify({'error': 'date_of_birth must be YYYY-MM-DD'}), 400

    if student:
        # Get current enrollment
        current_year = LocalAcademicYear.query.filter_by(is_current=True).first()
        enrollment   = None
        if current_year:
            enrollment = LocalEnrollment.query.filter_by(
                student_id=student.id,
                academic_year_id=current_year.id
            ).first()

        return jsonify({
            'found':      True,
            'source':     'local',
            'student':    student.to_dict(include_photo=True),
            'enrollment': enrollment.to_dict() if enrollment else None,
        }), 200

    # ── Not found locally ──────────────────────────────────────
    # Infer if cross-zone search is possible
    cross_zone_possible = False
    inferred_zone       = None

    if national_id and national_id.startswith('GQ-'):
        parts = national_id.split('-')
        if len(parts) >= 2:
            inferred_zone       = parts[1]
            cross_zone_possible = True

    return jsonify({
        'found':               False,
        'source':              'local',
        'cross_zone_available': cross_zone_possible,
        'inferred_origin_zone': inferred_zone,
        'message':             (
            f'Student not found in this zone. '
            f'The national ID suggests they are registered in zone {inferred_zone}. '
            f'Use the transfer request endpoint to request their record.'
        ) if cross_zone_possible else 'Student not found in this zone registry.'
    }), 200


# ── Cross-zone transfer request ────────────────────────────────
@school_bp.route('/transfer-request', methods=['POST'])
@role_required('school_viewer')
def transfer_request():
    """
    Formally request a student record from another zone.
    Only school_viewer (school officials) can trigger this.
    Every request is logged with the official's identity.
    """
    data = request.get_json()

    national_id = data.get('national_id', '').strip().upper()
    first_name  = data.get('first_name', '').strip()
    last_name   = data.get('last_name',  '').strip()
    dob         = data.get('date_of_birth', '').strip()

    if not national_id and not (first_name and last_name and dob):
        return jsonify({'error': 'Provide national_id OR (first_name + last_name + date_of_birth)'}), 400

    user   = g.current_user
    school = user.school

    result = request_student_record(
        national_id            = national_id or None,
        requesting_user_id     = user.id,
        requesting_user_name   = user.full_name,
        requesting_school_name = school.name if school else 'Unknown school',
        first_name             = first_name or None,
        last_name              = last_name  or None,
        dob                    = dob        or None,
    )

    if result.get('found'):
        return jsonify({
            'found':         True,
            'source':        'cross_zone',
            'source_zone':   result.get('source_zone'),
            'mtls_verified': result.get('mtls_verified'),
            'request_id':    result.get('request_id'),
            'student':       result.get('student'),
            'enrollments':   result.get('enrollments'),
            'grades_by_year': result.get('grades_by_year'),
        }), 200
    else:
        return jsonify({
            'found':      False,
            'source':     'cross_zone',
            'error':      result.get('error'),
            'request_id': result.get('request_id'),
        }), 200


# ── Student detail ─────────────────────────────────────────────
@school_bp.route('/student/<int:student_id>', methods=['GET'])
@role_required('school_viewer')
def student_detail(student_id):
    """
    Full student detail including all enrollments.
    school_viewer scoped to their own school's students.
    """
    user    = g.current_user
    student = LocalStudent.query.get_or_404(student_id)

    # Verify student is enrolled at this school
    if user.role == 'school_viewer' and user.school_id:
        enrolled_here = LocalEnrollment.query.filter_by(
            student_id=student.id,
            school_id=user.school_id
        ).first()
        if not enrolled_here:
            return jsonify({'error': 'Student not enrolled at your school'}), 403

    enrollments = student.enrollments.order_by(LocalEnrollment.enrolled_at.desc()).all()
    return jsonify({
        'student':     student.to_dict(include_photo=True),
        'enrollments': [e.to_dict() for e in enrollments],
    }), 200


# ── Report card JSON ───────────────────────────────────────────
@school_bp.route('/report-card', methods=['GET'])
@role_required('school_viewer')
def report_card_json():
    """
    Return structured report card data for a student and academic year.
    Used to render the on-screen report card view.
    """
    student_id       = request.args.get('student_id',       type=int)
    academic_year_id = request.args.get('academic_year_id', type=int)

    if not student_id:
        return jsonify({'error': 'student_id required'}), 400

    student    = LocalStudent.query.get_or_404(student_id)
    user       = g.current_user

    # Scope check
    if user.role == 'school_viewer' and user.school_id:
        enrolled = LocalEnrollment.query.filter_by(
            student_id=student.id, school_id=user.school_id
        ).first()
        if not enrolled:
            return jsonify({'error': 'Student not enrolled at your school'}), 403

    # Default to current year if not specified
    if not academic_year_id:
        ay = LocalAcademicYear.query.filter_by(is_current=True).first()
        academic_year_id = ay.id if ay else None

    if not academic_year_id:
        return jsonify({'error': 'No academic year found'}), 404

    enrollment = LocalEnrollment.query.filter_by(
        student_id=student_id,
        academic_year_id=academic_year_id
    ).first()

    if not enrollment:
        return jsonify({'error': 'No enrollment found for this student and year'}), 404

    academic_year = LocalAcademicYear.query.get(academic_year_id)

    # Build grade matrix
    courses = list(enrollment.courses.order_by(LocalCourse.order_index, LocalCourse.name))
    grades  = LocalGrade.query.filter_by(enrollment_id=enrollment.id).all()

    # grade_map: {course_id: {period: {score, label, is_passing}}}
    grade_map = {}
    for grade in grades:
        if grade.course_id not in grade_map:
            grade_map[grade.course_id] = {}
        grade_map[grade.course_id][grade.period] = {
            'score':      grade.score,
            'label':      grade.label,
            'is_passing': grade.is_passing,
            'comment':    grade.teacher_comment,
        }

    # Detect which periods have data
    used_periods = {g.period for g in grades}
    period_order = ['T1', 'T2', 'T3', 'JUNIO', 'SEPTIEMBRE', 'FINAL']
    active_periods = [p for p in period_order if p in used_periods]

    subjects = []
    for course in courses:
        subj = {
            'course_id':   course.id,
            'name':        course.name,
            'is_core':     course.is_core,
            'grades':      {}
        }
        for period in active_periods:
            subj['grades'][period] = grade_map.get(course.id, {}).get(period)
        subjects.append(subj)

    return jsonify({
        'student':      student.to_dict(include_photo=True),
        'enrollment':   enrollment.to_dict(),
        'school':       enrollment.school.to_dict() if enrollment.school else {},
        'academic_year': academic_year.to_dict(),
        'active_periods': active_periods,
        'period_labels': {
            'T1':         '1er Trimestre',
            'T2':         '2º Trimestre',
            'T3':         '3er Trimestre',
            'JUNIO':      'Conv. Junio',
            'SEPTIEMBRE': 'Conv. Septiembre',
            'FINAL':      'Calificación Final',
        },
        'subjects':      subjects,
        'conduct': {
            'grade': enrollment.conduct_grade,
            'label': enrollment.conduct_label,
        },
        'attendance': {
            'days_present':    enrollment.days_present,
            'days_absent':     enrollment.days_absent,
            'days_tardy':      enrollment.days_tardy,
            'attendance_rate': enrollment.attendance_rate,
        },
        'promotion_status': enrollment.promotion_status,
    }), 200


# ── Report card PDF download ───────────────────────────────────
@school_bp.route('/report-card/pdf', methods=['GET'])
@role_required('school_viewer')
def report_card_pdf():
    """Download the official PDF report card for a student and academic year."""
    student_id       = request.args.get('student_id',       type=int)
    academic_year_id = request.args.get('academic_year_id', type=int)

    if not student_id:
        return jsonify({'error': 'student_id required'}), 400

    student = LocalStudent.query.get_or_404(student_id)
    user    = g.current_user

    if user.role == 'school_viewer' and user.school_id:
        enrolled = LocalEnrollment.query.filter_by(
            student_id=student.id, school_id=user.school_id
        ).first()
        if not enrolled:
            return jsonify({'error': 'Student not enrolled at your school'}), 403

    if not academic_year_id:
        ay = LocalAcademicYear.query.filter_by(is_current=True).first()
        academic_year_id = ay.id if ay else None

    pdf_bytes = generate_report_card(student_id, academic_year_id)
    if not pdf_bytes:
        return jsonify({'error': 'Could not generate report card — check enrollment data'}), 404

    return send_file(
        BytesIO(pdf_bytes),
        mimetype='application/pdf',
        as_attachment=True,
        download_name=f"boletin_{student.national_id}_{academic_year_id}.pdf"
    )


# ── Transfer request log ───────────────────────────────────────
@school_bp.route('/transfer-log', methods=['GET'])
@role_required('school_viewer')
def transfer_log():
    """
    View transfer request history for this school official.
    school_viewer sees only their own requests.
    zone_admin sees all requests in the zone.
    """
    user = g.current_user
    page = request.args.get('page', 1, type=int)

    query = TransferRequestLog.query.order_by(
        TransferRequestLog.requested_at.desc()
    )

    if user.role == 'school_viewer':
        query = query.filter_by(requested_by_user_id=user.id)

    result = query.paginate(page=page, per_page=20, error_out=False)

    return jsonify({
        'requests': [r.to_dict() for r in result.items],
        'total':    result.total,
        'page':     result.page,
        'pages':    result.pages,
    }), 200
