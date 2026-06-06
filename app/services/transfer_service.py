# zone_node/app/services/transfer_service.py
"""
Cross-zone student record transfer service.
Peer-to-peer: requesting zone contacts origin zone directly.
No routing through Malabo.

Security model:
  - mTLS: both nodes present Ministry-issued certificates
  - [SECURITY PARTNER]: Ministry CA issues one cert per zone node.
    Cert CN = zone code (e.g. "CN=BIO"). Fingerprint stored in zone_registry.
  - Every request logged at both ends (TransferRequestLog)
  - Origin zone verifies: is the requested student actually ours?
  - Origin zone verifies: is the requesting cert fingerprint expected?

[NETWORK ENGINEER]:
  - Port 5443 reserved for inter-zone mTLS traffic
  - Firewall: only allow port 5443 from known zone node IPs
  - Cert paths configured in .env
"""
import os
import ssl
import uuid
import hashlib
import logging
import requests
from datetime import datetime

from ..models import db, ZoneRegistry, TransferRequestLog, LocalStudent, LocalEnrollment, LocalGrade, LocalCourse

log = logging.getLogger('transfer_service')

ZONE_CODE     = os.environ.get('ZONE_CODE', 'BIO')
ZONE_NAME     = os.environ.get('ZONE_NAME', 'Bioko')
MTLS_CERT     = os.environ.get('MTLS_CERT_PATH', 'certs/zone.crt')
MTLS_KEY      = os.environ.get('MTLS_KEY_PATH',  'certs/zone.key')
MTLS_CA_CERT  = os.environ.get('MTLS_CA_CERT_PATH', 'certs/ministry_ca.crt')
TRANSFER_PORT = int(os.environ.get('TRANSFER_PORT', 5443))
REQUEST_TIMEOUT = int(os.environ.get('TRANSFER_TIMEOUT_SEC', 15))


def _certs_configured() -> bool:
    """Check if mTLS cert files exist."""
    return all(os.path.exists(p) for p in [MTLS_CERT, MTLS_KEY, MTLS_CA_CERT])


def _get_cert_fingerprint(cert_path: str) -> str:
    """Compute SHA-256 fingerprint of a PEM certificate."""
    try:
        cert = ssl.PEM_cert_to_DER_cert(open(cert_path).read())
        return hashlib.sha256(cert).hexdigest()
    except Exception:
        return None


def _infer_zone_from_national_id(national_id: str) -> str:
    """
    Extract zone code from national ID.
    Format: GQ-[ZONE]-[YEAR]-[SEQ]
    e.g. GQ-WNZ-2023-001234 → WNZ
    """
    parts = national_id.upper().split('-')
    if len(parts) >= 2:
        return parts[1]
    return None


def request_student_record(
    national_id: str,
    requesting_user_id: int,
    requesting_user_name: str,
    requesting_school_name: str,
    first_name: str = None,
    last_name: str = None,
    dob: str = None,
) -> dict:
    """
    Request a student's full academic record from the origin zone.
    Called when local search returns no result.

    Returns dict with keys:
      found, student, enrollments, grades_by_year, source_zone, request_id
    Or: found=False, error=str
    """
    request_id = str(uuid.uuid4())

    # Determine origin zone
    origin_zone_code = None
    if national_id:
        origin_zone_code = _infer_zone_from_national_id(national_id)

    if not origin_zone_code:
        return {'found': False, 'error': 'Cannot determine origin zone. Provide national ID with zone prefix (e.g. GQ-WNZ-...).'}

    if origin_zone_code == ZONE_CODE:
        return {'found': False, 'error': 'Student not found in this zone registry.'}

    # Look up peer zone
    peer = ZoneRegistry.query.filter_by(
        zone_code=origin_zone_code, is_active=True
    ).first()

    if not peer:
        return {'found': False, 'error': f'Zone {origin_zone_code} is not registered as a known peer. Contact the Ministry.'}

    # Log the outbound request
    log_entry = TransferRequestLog(
        request_id           = request_id,
        direction            = 'outbound',
        requesting_zone      = ZONE_CODE,
        origin_zone          = origin_zone_code,
        student_national_id  = national_id or f'{first_name} {last_name} {dob}',
        requested_by_user_id = requesting_user_id,
        requested_by_name    = requesting_user_name,
        school_name          = requesting_school_name,
        status               = 'pending',
        mtls_verified        = False,
    )
    db.session.add(log_entry)
    db.session.commit()

    # Build request payload
    payload = {
        'request_id':       request_id,
        'requesting_zone':  ZONE_CODE,
        'requesting_zone_name': ZONE_NAME,
        'national_id':      national_id,
        'first_name':       first_name,
        'last_name':        last_name,
        'date_of_birth':    dob,
        'school_name':      requesting_school_name,
        'requested_by':     requesting_user_name,
    }

    try:
        # mTLS request
        if _certs_configured():
            response = requests.post(
                f"https://{peer.api_endpoint}:{TRANSFER_PORT}/api/transfer/provide",
                json=payload,
                cert=(MTLS_CERT, MTLS_KEY),
                verify=MTLS_CA_CERT,
                timeout=REQUEST_TIMEOUT,
            )
            log_entry.mtls_verified = True
        else:
            # [SECURITY PARTNER]: certs not yet installed — fallback HTTP for development only
            # THIS MUST NOT BE USED IN PRODUCTION
            log.warning("mTLS certs not configured — using HTTP fallback (DEVELOPMENT ONLY)")
            response = requests.post(
                f"http://{peer.api_endpoint}:{TRANSFER_PORT}/api/transfer/provide",
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )

        if response.status_code == 200:
            data = response.json()
            log_entry.status       = 'fulfilled'
            log_entry.fulfilled_at = datetime.utcnow()
            peer.last_contact_at   = datetime.utcnow()
            db.session.commit()

            return {
                'found':        True,
                'student':      data.get('student'),
                'enrollments':  data.get('enrollments', []),
                'grades_by_year': data.get('grades_by_year', {}),
                'source_zone':  origin_zone_code,
                'request_id':   request_id,
                'mtls_verified': log_entry.mtls_verified,
            }

        elif response.status_code == 404:
            log_entry.status = 'not_found'
            db.session.commit()
            return {'found': False, 'error': f'Student not found in zone {origin_zone_code}.', 'request_id': request_id}

        elif response.status_code == 403:
            log_entry.status = 'auth_failed'
            log_entry.rejection_reason = response.json().get('error', 'Auth failed')
            db.session.commit()
            return {'found': False, 'error': 'Authentication rejected by origin zone. Contact Ministry.', 'request_id': request_id}

        else:
            log_entry.status = 'rejected'
            log_entry.rejection_reason = f"HTTP {response.status_code}"
            db.session.commit()
            return {'found': False, 'error': f'Origin zone returned error {response.status_code}.', 'request_id': request_id}

    except requests.exceptions.SSLError as e:
        log_entry.status = 'auth_failed'
        log_entry.rejection_reason = f"SSL/mTLS error: {e}"
        db.session.commit()
        log.error(f"mTLS error contacting {origin_zone_code}: {e}")
        return {'found': False, 'error': 'Secure connection failed. Certificate may be invalid. Contact the Ministry security team.'}

    except requests.exceptions.ConnectionError as e:
        log_entry.status = 'rejected'
        log_entry.rejection_reason = f"Connection error: {e}"
        db.session.commit()
        return {'found': False, 'error': f'Cannot reach zone {origin_zone_code}. They may be offline. Try again later.'}

    except requests.exceptions.Timeout:
        log_entry.status = 'rejected'
        log_entry.rejection_reason = 'Timeout'
        db.session.commit()
        return {'found': False, 'error': f'Zone {origin_zone_code} did not respond in time. Try again later.'}


def provide_student_record(
    request_id: str,
    requesting_zone: str,
    national_id: str,
    first_name: str = None,
    last_name: str  = None,
    dob_str: str    = None,
    requesting_school: str = None,
    requesting_user: str   = None,
    peer_cert_fingerprint: str = None,
) -> dict:
    """
    Called on the ORIGIN zone when a peer zone requests a student record.
    Verifies the request is legitimate, logs it, then returns the record.
    """
    from datetime import date

    # Verify requesting zone is a registered peer
    peer = ZoneRegistry.query.filter_by(
        zone_code=requesting_zone, is_active=True
    ).first()

    # Log the inbound request immediately (before any verification)
    log_entry = TransferRequestLog(
        request_id           = request_id,
        direction            = 'inbound',
        requesting_zone      = requesting_zone,
        origin_zone          = ZONE_CODE,
        student_national_id  = national_id or f'{first_name} {last_name} {dob_str}',
        requested_by_name    = requesting_user,
        school_name          = requesting_school,
        status               = 'pending',
        mtls_verified        = peer_cert_fingerprint is not None,
        cert_fingerprint_seen = peer_cert_fingerprint,
    )
    db.session.add(log_entry)
    db.session.commit()

    # Reject unknown zones
    if not peer:
        log_entry.status = 'auth_failed'
        log_entry.rejection_reason = f'Zone {requesting_zone} not in registry'
        db.session.commit()
        log.warning(f"Rejected transfer request from unknown zone: {requesting_zone}")
        return None, 403, 'Requesting zone not recognized'

    # [SECURITY PARTNER]: verify cert fingerprint matches expected
    if peer.cert_fingerprint and peer_cert_fingerprint:
        if peer_cert_fingerprint != peer.cert_fingerprint:
            log_entry.status = 'auth_failed'
            log_entry.rejection_reason = 'Certificate fingerprint mismatch'
            db.session.commit()
            log.warning(f"Cert fingerprint mismatch from zone {requesting_zone}")
            return None, 403, 'Certificate fingerprint does not match registered certificate'

    # Find student
    student = None
    if national_id:
        student = LocalStudent.query.filter_by(national_id=national_id.upper()).first()

    if not student and first_name and last_name and dob_str:
        try:
            dob = date.fromisoformat(dob_str)
            student = LocalStudent.query.filter_by(
                first_name=first_name.strip(),
                last_name=last_name.strip(),
                date_of_birth=dob,
            ).first()
        except ValueError:
            pass

    if not student:
        log_entry.status = 'not_found'
        db.session.commit()
        return None, 404, 'Student not found in this zone'

    # Verify student belongs to this zone
    if student.zone_code != ZONE_CODE:
        log_entry.status = 'rejected'
        log_entry.rejection_reason = f'Student zone {student.zone_code} does not match this node {ZONE_CODE}'
        db.session.commit()
        return None, 403, 'Student does not belong to this zone'

    # Build full academic record
    enrollments_data = []
    grades_by_year   = {}

    for enrollment in student.enrollments.order_by(LocalEnrollment.enrolled_at).all():
        year_label = enrollment.academic_year.label if enrollment.academic_year else 'N/A'
        enr_dict   = enrollment.to_dict()
        enr_dict['school_name']  = enrollment.school.name if enrollment.school else 'N/A'
        enr_dict['academic_year'] = year_label
        enrollments_data.append(enr_dict)

        # Grades for this enrollment
        year_grades = {}
        for grade in enrollment.grades:
            course_name = LocalCourse.query.get(grade.course_id).name if grade.course_id else 'N/A'
            if course_name not in year_grades:
                year_grades[course_name] = {}
            year_grades[course_name][grade.period] = {
                'score': grade.score,
                'label': grade.label,
                'is_passing': grade.is_passing,
            }

        grades_by_year[year_label] = year_grades

    log_entry.status       = 'fulfilled'
    log_entry.fulfilled_at = datetime.utcnow()
    db.session.commit()
    log.info(f"Transfer fulfilled: student {student.national_id} → zone {requesting_zone} (request {request_id})")

    return {
        'student':       student.to_dict(include_photo=False),
        'enrollments':   enrollments_data,
        'grades_by_year': grades_by_year,
        'origin_zone':   ZONE_CODE,
        'request_id':    request_id,
    }, 200, None
