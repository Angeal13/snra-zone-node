# zone_node/app/services/report_card_service.py
"""
Spanish-style report card (Boletín de Notas) generator.
One report card per student per academic year.

Layout:
  - Header: school crest area, school name, academic year, student info, photo
  - Grade table: subjects (rows) × trimesters (cols) + Final
  - Each cell: number + label (Suficiente, Bien, Notable, Sobresaliente, Insuficiente)
  - Bottom: Comportamiento, Asistencia, Decisión (Promovido / Recuperación / Repetidor)
  - Footer: school stamp area, tutor signature, date

No US GPA — Spanish format only.
"""
import os
import io
from datetime import datetime
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable, Image as RLImage, KeepTogether)
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT

from ..models import LocalStudent, LocalEnrollment, LocalGrade, LocalCourse, LocalAcademicYear

# ── Colors ────────────────────────────────────────────────────
NAVY    = colors.HexColor('#003366')
BLUE    = colors.HexColor('#0066CC')
LIGHT   = colors.HexColor('#E8F0F8')
GREEN   = colors.HexColor('#1A7F37')
AMBER   = colors.HexColor('#7A5C00')
RED     = colors.HexColor('#A32D2D')
GREY    = colors.HexColor('#666666')
WHITE   = colors.white
BLACK   = colors.black

PERIODS = ['T1', 'T2', 'T3', 'JUNIO', 'SEPTIEMBRE', 'FINAL']
PERIOD_LABELS = {
    'T1':          '1er Trim.',
    'T2':          '2º Trim.',
    'T3':          '3er Trim.',
    'JUNIO':       'Conv. Junio',
    'SEPTIEMBRE':  'Conv. Sept.',
    'FINAL':       'FINAL',
}

SCORE_COLORS = {
    'Sobresaliente': colors.HexColor('#1A7F37'),
    'Notable':       colors.HexColor('#0066CC'),
    'Bien':          colors.HexColor('#7A5C00'),
    'Suficiente':    colors.HexColor('#555555'),
    'Insuficiente':  colors.HexColor('#A32D2D'),
}


def _score_cell(score, label):
    """Format a grade cell: number on top, label below."""
    if score is None:
        return '—'
    color = SCORE_COLORS.get(label, BLACK)
    return f"{score:.1f}\n{label}"


def generate_report_card(student_id: int, academic_year_id: int,
                          school_name: str = None) -> bytes:
    """
    Generate a PDF report card for a student for a given academic year.
    Returns PDF bytes.
    """
    student    = LocalStudent.query.get(student_id)
    enrollment = LocalEnrollment.query.filter_by(
        student_id=student_id,
        academic_year_id=academic_year_id
    ).first()

    if not student or not enrollment:
        return None

    academic_year = LocalAcademicYear.query.get(academic_year_id)
    year_label    = academic_year.label if academic_year else 'N/A'
    school        = enrollment.school
    school_name   = school.name if school else (school_name or 'N/A')

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=1.5*cm,
        leftMargin=1.5*cm,
        topMargin=1.5*cm,
        bottomMargin=1.5*cm,
    )

    styles = getSampleStyleSheet()
    story  = []

    title_style   = ParagraphStyle('title',   fontSize=14, fontName='Helvetica-Bold',
                                    alignment=TA_CENTER, textColor=NAVY, spaceAfter=2)
    sub_style     = ParagraphStyle('sub',     fontSize=10, fontName='Helvetica',
                                    alignment=TA_CENTER, textColor=GREY, spaceAfter=4)
    label_style   = ParagraphStyle('label',   fontSize=9,  fontName='Helvetica-Bold',
                                    textColor=GREY)
    value_style   = ParagraphStyle('value',   fontSize=9,  fontName='Helvetica',
                                    textColor=BLACK)
    section_style = ParagraphStyle('section', fontSize=10, fontName='Helvetica-Bold',
                                    textColor=WHITE, spaceBefore=8, spaceAfter=2)

    # ── Header ─────────────────────────────────────────────────
    story.append(Paragraph("REPÚBLICA DE GUINEA ECUATORIAL", sub_style))
    story.append(Paragraph("MINISTERIO DE EDUCACIÓN Y CIENCIA", sub_style))
    story.append(Paragraph(school_name.upper(), title_style))
    story.append(Paragraph(f"BOLETÍN DE CALIFICACIONES — CURSO {year_label}", title_style))
    story.append(HRFlowable(width='100%', thickness=2, color=NAVY))
    story.append(Spacer(1, 0.3*cm))

    # ── Student info ───────────────────────────────────────────
    dob_str = student.date_of_birth.strftime('%d/%m/%Y') if student.date_of_birth else 'N/A'

    # Photo placeholder or actual photo
    photo_cell = ''
    if student.photo_path and os.path.exists(student.photo_path):
        try:
            photo_cell = RLImage(student.photo_path, width=2.2*cm, height=2.6*cm)
        except Exception:
            photo_cell = Paragraph('[Foto]', sub_style)
    else:
        photo_cell = Paragraph('[Foto]', ParagraphStyle('ph', fontSize=8, alignment=TA_CENTER,
                                                         textColor=GREY))

    info_data = [
        [Paragraph('<b>Apellidos y Nombre:</b>', label_style),
         Paragraph(f"{student.last_name}, {student.first_name}"
                   + (f" {student.second_last_name}" if student.second_last_name else ""),
                   value_style),
         '', photo_cell],
        [Paragraph('<b>Nº ID Nacional:</b>', label_style),
         Paragraph(student.national_id, value_style), '', ''],
        [Paragraph('<b>Fecha de Nacimiento:</b>', label_style),
         Paragraph(dob_str, value_style), '', ''],
        [Paragraph('<b>Curso / Nivel:</b>', label_style),
         Paragraph(f"{enrollment.grade_level} — {enrollment.education_level.capitalize()}", value_style),
         '', ''],
        [Paragraph('<b>Tutor/a:</b>', label_style),
         Paragraph('_________________________', value_style), '', ''],
    ]

    info_table = Table(info_data, colWidths=[4.0*cm, 8.0*cm, 0.5*cm, 2.5*cm])
    info_table.setStyle(TableStyle([
        ('VALIGN',    (0,0), (-1,-1), 'MIDDLE'),
        ('ROWSPAN',   (3,0), (3,4), 4),
        ('GRID',      (0,0), (2,-1), 0.3, colors.HexColor('#CCCCCC')),
        ('BACKGROUND',(0,0), (0,-1), LIGHT),
        ('ROWBACKGROUNDS', (0,0), (2,-1), [WHITE, colors.HexColor('#F5F5F5')]),
        ('PADDING',   (0,0), (-1,-1), 4),
        ('SPAN',      (3,0), (3,4)),
        ('ALIGN',     (3,0), (3,0), 'CENTER'),
        ('BOX',       (3,0), (3,4), 0.5, colors.HexColor('#CCCCCC')),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 0.4*cm))

    # ── Grade table ────────────────────────────────────────────
    # Header row
    used_periods = _get_used_periods(enrollment.id)
    period_cols  = [p for p in PERIODS if p in used_periods]

    col_header = [Paragraph('<b>Asignatura</b>',
                             ParagraphStyle('ch', fontSize=9, fontName='Helvetica-Bold', textColor=WHITE))]
    for p in period_cols:
        col_header.append(Paragraph(f'<b>{PERIOD_LABELS[p]}</b>',
                                     ParagraphStyle('ph', fontSize=8, fontName='Helvetica-Bold',
                                                    textColor=WHITE, alignment=TA_CENTER)))

    grade_rows = [col_header]

    # Subject rows
    courses = (LocalCourse.query
               .join(enrollment.courses.property.secondary,
                     LocalCourse.id == enrollment.courses.property.secondary.c.course_id)
               .filter(enrollment.courses.property.secondary.c.enrollment_id == enrollment.id)
               .order_by(LocalCourse.order_index, LocalCourse.name)
               .all())

    # fallback if join fails
    if not courses:
        courses = list(enrollment.courses.order_by(LocalCourse.order_index, LocalCourse.name))

    # Build grade lookup: {course_id: {period: grade}}
    grade_map = {}
    for grade in enrollment.grades:
        if grade.course_id not in grade_map:
            grade_map[grade.course_id] = {}
        grade_map[grade.course_id][grade.period] = grade

    for course in courses:
        row = [Paragraph(course.name, ParagraphStyle('cn', fontSize=9, fontName='Helvetica'))]
        for period in period_cols:
            grade = grade_map.get(course.id, {}).get(period)
            if grade and grade.score is not None:
                score_txt = f"{grade.score:.1f}"
                label_txt = grade.label or ''
                cell_color = SCORE_COLORS.get(label_txt, BLACK)
                cell = Paragraph(
                    f'<font size="10"><b>{score_txt}</b></font><br/>'
                    f'<font size="7" color="#{_hex(cell_color)}">{label_txt}</font>',
                    ParagraphStyle('gc', alignment=TA_CENTER, leading=12)
                )
            else:
                cell = Paragraph('—', ParagraphStyle('empty', fontSize=9,
                                                       alignment=TA_CENTER, textColor=GREY))
            row.append(cell)
        grade_rows.append(row)

    # Column widths: subject name wide, grade columns equal
    subject_w = 5.5*cm
    period_w  = (A4[0] - 3*cm - subject_w) / max(len(period_cols), 1)
    col_widths = [subject_w] + [period_w] * len(period_cols)

    grade_table = Table(grade_rows, colWidths=col_widths, repeatRows=1)

    ts = TableStyle([
        ('BACKGROUND',    (0,0), (-1,0), NAVY),
        ('TEXTCOLOR',     (0,0), (-1,0), WHITE),
        ('FONTNAME',      (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE',      (0,0), (-1,0), 9),
        ('ROWBACKGROUNDS',(0,1), (-1,-1), [WHITE, LIGHT]),
        ('GRID',          (0,0), (-1,-1), 0.3, colors.HexColor('#CCCCCC')),
        ('VALIGN',        (0,0), (-1,-1), 'MIDDLE'),
        ('PADDING',       (0,0), (-1,-1), 4),
        ('ALIGN',         (1,0), (-1,-1), 'CENTER'),
        # Highlight FINAL column if present
    ])

    # Bold the FINAL column
    if 'FINAL' in period_cols:
        final_col = period_cols.index('FINAL') + 1
        ts.add('FONTNAME',   (final_col, 0), (final_col, -1), 'Helvetica-Bold')
        ts.add('BACKGROUND', (final_col, 0), (final_col,  0), colors.HexColor('#001A33'))

    grade_table.setStyle(ts)
    story.append(grade_table)
    story.append(Spacer(1, 0.4*cm))

    # ── Bottom section: Comportamiento + Asistencia + Decisión ─
    bottom_data = [
        [
            Paragraph('<b>Comportamiento:</b>', label_style),
            Paragraph(
                f"{enrollment.conduct_grade or '—'}  {enrollment.conduct_label or ''}",
                value_style
            ),
            Paragraph('<b>Días de clase:</b>', label_style),
            Paragraph(f"Asistidos: {enrollment.days_present}   Faltas: {enrollment.days_absent}"
                      + (f"   Retrasos: {enrollment.days_tardy}" if enrollment.days_tardy else ''),
                      value_style),
        ],
        [
            Paragraph('<b>DECISIÓN FINAL:</b>', label_style),
            Paragraph(f"<b>{enrollment.promotion_status or 'Pendiente'}</b>",
                      ParagraphStyle('decision', fontSize=11, fontName='Helvetica-Bold',
                                      textColor=_promotion_color(enrollment.promotion_status))),
            '', '',
        ],
    ]
    bottom_table = Table(bottom_data, colWidths=[3.5*cm, 6.0*cm, 3.0*cm, 5.5*cm])
    bottom_table.setStyle(TableStyle([
        ('BOX',        (0,0), (-1,-1), 0.5, NAVY),
        ('INNERGRID',  (0,0), (-1,-1), 0.3, colors.HexColor('#CCCCCC')),
        ('BACKGROUND', (0,0), (0,-1), LIGHT),
        ('BACKGROUND', (0,1), (-1,1), colors.HexColor('#F0F4F8')),
        ('VALIGN',     (0,0), (-1,-1), 'MIDDLE'),
        ('PADDING',    (0,0), (-1,-1), 5),
        ('SPAN',       (1,1), (-1,1)),
    ]))
    story.append(bottom_table)
    story.append(Spacer(1, 0.5*cm))

    # ── Signatures ─────────────────────────────────────────────
    sig_data = [[
        Paragraph('Firma del Tutor/a:\n\n\n_______________________', value_style),
        Paragraph('Firma del Director/a:\n\n\n_______________________', value_style),
        Paragraph(f"Fecha: {datetime.today().strftime('%d/%m/%Y')}\n\n\nSello del Centro:", value_style),
    ]]
    sig_table = Table(sig_data, colWidths=[6.0*cm, 6.0*cm, 6.0*cm])
    sig_table.setStyle(TableStyle([
        ('ALIGN',   (0,0), (-1,-1), 'CENTER'),
        ('VALIGN',  (0,0), (-1,-1), 'TOP'),
        ('PADDING', (0,0), (-1,-1), 8),
    ]))
    story.append(sig_table)

    # ── Footer ─────────────────────────────────────────────────
    story.append(HRFlowable(width='100%', thickness=1, color=GREY))
    story.append(Paragraph(
        f"Documento generado por SNRA — Sistema Nacional de Registros Académicos · "
        f"ID Alumno: {student.national_id} · {datetime.utcnow().strftime('%d/%m/%Y %H:%M')} UTC",
        ParagraphStyle('footer', fontSize=7, textColor=GREY, alignment=TA_CENTER)
    ))

    doc.build(story)
    buf.seek(0)
    return buf.read()


def _get_used_periods(enrollment_id: int) -> set:
    """Return set of period types that have at least one grade entry."""
    grades = LocalGrade.query.filter_by(enrollment_id=enrollment_id).all()
    return {g.period for g in grades} or {'T1', 'T2', 'T3', 'FINAL'}


def _promotion_color(status: str):
    if not status:
        return GREY
    s = status.lower()
    if 'promovido' in s:
        return GREEN
    if 'recuperaci' in s:
        return AMBER
    if 'repetidor' in s:
        return RED
    return GREY


def _hex(color) -> str:
    """Convert reportlab color to hex string (no #)."""
    try:
        r = int(color.red * 255)
        g = int(color.green * 255)
        b = int(color.blue * 255)
        return f"{r:02X}{g:02X}{b:02X}"
    except Exception:
        return "000000"
