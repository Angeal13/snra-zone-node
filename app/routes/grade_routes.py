# zone_node/app/routes/grade_routes.py
"""
Grade entry routes — grade_staff and zone_admin only.
Schools (school_viewer) cannot access these routes.
Grades stored as 0-10 number + Spanish label.
"""
from flask import Blueprint, request, jsonify, g, send_file
from io import BytesIO
from datetime import datetime
import pandas as pd

from ..models import (db, LocalGrade, LocalEnrollment, LocalCourse,
                       LocalAcademicYear, GradeAuditLog)
from .auth_routes import role_required

grades_bp = Blueprint('grades', __name__, url_prefix='/api/grades')

VALID_PERIODS = {'T1', 'T2', 'T3', 'JUNIO', 'SEPTIEMBRE', 'FINAL'}


def _enter_or_update(enrollment_id, course_id, period, score,
                      classwork, exam, comment, user_id, reason='Entrada manual'):
    if period not in VALID_PERIODS:
        raise ValueError(f"Period must be one of: {', '.join(sorted(VALID_PERIODS))}")

    if score is not None and not (0.0 <= float(score) <= 10.0):
        raise ValueError("Score must be between 0.0 and 10.0")

    existing = LocalGrade.query.filter_by(
        enrollment_id=enrollment_id,
        course_id=course_id,
        period=period,
    ).first()

    if existing:
        if existing.is_locked:
            raise ValueError("Grade is locked. Requires zone_admin approval to modify.")
        # Audit log
        db.session.add(GradeAuditLog(
            grade_id      = existing.id,
            old_score     = existing.score,
            new_score     = float(score) if score is not None else None,
            old_label     = existing.label,
            new_label     = None,
            change_reason = reason,
            changed_by    = user_id,
        ))
        existing.score           = float(score) if score is not None else None
        existing.classwork_score = float(classwork) if classwork is not None else existing.classwork_score
        existing.exam_score      = float(exam)      if exam      is not None else existing.exam_score
        existing.teacher_comment = comment if comment is not None else existing.teacher_comment
        existing.modified_by     = user_id
        existing.modified_at     = datetime.utcnow()
        existing.synced_to_central = False
        existing.compute()
        db.session.commit()
        return existing

    grade = LocalGrade(
        enrollment_id    = enrollment_id,
        course_id        = course_id,
        period           = period,
        score            = float(score) if score is not None else None,
        classwork_score  = float(classwork) if classwork is not None else None,
        exam_score       = float(exam)      if exam      is not None else None,
        teacher_comment  = comment,
        entered_by       = user_id,
        synced_to_central = False,
    )
    grade.compute()
    db.session.add(grade)
    db.session.commit()
    return grade


@grades_bp.route('', methods=['POST'])
@role_required('grade_staff')
def enter_grade():
    data = request.get_json()
    required = ['enrollment_id', 'course_id', 'period']
    for f in required:
        if f not in data:
            return jsonify({'error': f'{f} required'}), 400
    try:
        grade = _enter_or_update(
            enrollment_id = data['enrollment_id'],
            course_id     = data['course_id'],
            period        = data['period'].upper(),
            score         = data.get('score'),
            classwork     = data.get('classwork_score'),
            exam          = data.get('exam_score'),
            comment       = data.get('teacher_comment', ''),
            user_id       = g.current_user.id,
            reason        = data.get('change_reason', 'Entrada manual'),
        )
        return jsonify(grade.to_dict()), 201
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@grades_bp.route('/bulk-upload', methods=['POST'])
@role_required('grade_staff')
def bulk_upload():
    """
    Upload Excel file with grades.
    Required columns: enrollment_id, course_id, period, score
    Optional: classwork_score, exam_score, teacher_comment
    Period values: T1, T2, T3, JUNIO, SEPTIEMBRE, FINAL
    """
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400

    file = request.files['file']
    if not file.filename.endswith(('.xlsx', '.xls', '.csv')):
        return jsonify({'error': 'File must be .xlsx, .xls or .csv'}), 400

    try:
        df = pd.read_csv(file.stream) if file.filename.endswith('.csv') \
             else pd.read_excel(BytesIO(file.read()))
    except Exception as e:
        return jsonify({'error': f'Cannot parse file: {e}'}), 400

    df.columns = df.columns.str.strip().str.lower().str.replace(' ', '_')
    # Accept Spanish column name aliases
    df.rename(columns={
        'nota':          'score',
        'calificacion':  'score',
        'trimestre':     'period',
        'trabajo':       'classwork_score',
        'examen':        'exam_score',
        'comentario':    'teacher_comment',
    }, inplace=True)

    missing = [c for c in ['enrollment_id', 'course_id', 'period'] if c not in df.columns]
    if missing:
        return jsonify({
            'error':   f'Missing columns: {missing}',
            'columns_found': list(df.columns),
            'hint':    'Required: enrollment_id, course_id, period, score. Period values: T1/T2/T3/JUNIO/SEPTIEMBRE/FINAL',
        }), 400

    success, errors = 0, []
    for i, row in df.iterrows():
        try:
            _enter_or_update(
                enrollment_id = int(row['enrollment_id']),
                course_id     = int(row['course_id']),
                period        = str(row['period']).strip().upper(),
                score         = float(row['score']) if pd.notna(row.get('score')) else None,
                classwork     = float(row['classwork_score']) if pd.notna(row.get('classwork_score')) else None,
                exam          = float(row['exam_score']) if pd.notna(row.get('exam_score')) else None,
                comment       = str(row.get('teacher_comment', '')) if pd.notna(row.get('teacher_comment')) else '',
                user_id       = g.current_user.id,
                reason        = 'Carga masiva Excel',
            )
            success += 1
        except Exception as e:
            errors.append({'row': i + 1, 'error': str(e)})

    return jsonify({'success': success, 'errors': errors, 'total': len(df)}), \
           200 if not errors else 207


@grades_bp.route('/template', methods=['GET'])
@role_required('grade_staff')
def download_template():
    """
    Download blank Excel grade entry template.
    Pre-filled with student names, courses, and enrollment IDs.
    """
    school_id        = request.args.get('school_id',        type=int)
    academic_year_id = request.args.get('academic_year_id', type=int)
    period           = request.args.get('period',           '').upper()

    rows = []
    if school_id and academic_year_id:
        enrollments = LocalEnrollment.query.filter_by(
            school_id=school_id,
            academic_year_id=academic_year_id,
            status='active'
        ).all()
        for enr in enrollments:
            student = enr.student
            for course in enr.courses.order_by(LocalCourse.order_index, LocalCourse.name):
                rows.append({
                    'enrollment_id':   enr.id,
                    'id_nacional':     student.national_id if student else '',
                    'apellidos_nombre': f"{student.last_name}, {student.first_name}" if student else '',
                    'curso':           enr.grade_level,
                    'course_id':       course.id,
                    'asignatura':      course.name,
                    'period':          period,
                    'score':           '',
                    'classwork_score': '',
                    'exam_score':      '',
                    'teacher_comment': '',
                })

    if not rows:
        rows = [{
            'enrollment_id':'', 'id_nacional':'', 'apellidos_nombre':'',
            'curso':'', 'course_id':'', 'asignatura':'',
            'period': period or 'T1/T2/T3/JUNIO/SEPT/FINAL',
            'score':'', 'classwork_score':'', 'exam_score':'', 'teacher_comment':'',
        }]

    df  = pd.DataFrame(rows)
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Calificaciones')
        ws = writer.sheets['Calificaciones']
        for col in ['C', 'F', 'K']:
            ws.column_dimensions[col].width = 30
        # Add grade scale note on a second sheet
        notes_df = pd.DataFrame([
            {'Puntuación': '9.0 – 10.0', 'Calificación': 'Sobresaliente'},
            {'Puntuación': '7.0 – 8.9',  'Calificación': 'Notable'},
            {'Puntuación': '6.0 – 6.9',  'Calificación': 'Bien'},
            {'Puntuación': '5.0 – 5.9',  'Calificación': 'Suficiente'},
            {'Puntuación': '0.0 – 4.9',  'Calificación': 'Insuficiente'},
            {'Puntuación': 'Periodos válidos', 'Calificación': 'T1 / T2 / T3 / JUNIO / SEPTIEMBRE / FINAL'},
        ])
        notes_df.to_excel(writer, index=False, sheet_name='Escala_Notas')

    buf.seek(0)
    fname = f"plantilla_notas_{period or 'trimestre'}.xlsx"
    return send_file(buf,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     as_attachment=True, download_name=fname)


@grades_bp.route('/lock', methods=['POST'])
@role_required('zone_admin')
def lock_period():
    """Lock all grades for a school + period. Only zone_admin can do this."""
    data      = request.get_json()
    school_id = data.get('school_id')
    period    = data.get('period', '').upper()
    if not school_id or not period:
        return jsonify({'error': 'school_id and period required'}), 400

    grades = (LocalGrade.query
              .join(LocalEnrollment)
              .filter(LocalEnrollment.school_id == school_id,
                      LocalGrade.period == period,
                      LocalGrade.is_locked == False)
              .all())
    for g in grades:
        g.is_locked = True
    db.session.commit()
    return jsonify({'locked': len(grades), 'period': period}), 200


@grades_bp.route('/<int:grade_id>/audit', methods=['GET'])
@role_required('zone_admin')
def audit_log(grade_id):
    """View full audit log for a grade record."""
    logs = GradeAuditLog.query.filter_by(grade_id=grade_id).order_by(
        GradeAuditLog.changed_at
    ).all()
    return jsonify([l.to_dict() for l in logs]), 200
