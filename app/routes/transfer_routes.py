# zone_node/app/routes/transfer_routes.py
"""
Transfer provider endpoint — receives inbound requests from peer zones.
Runs on port 5443 with mTLS.
[NETWORK ENGINEER]: bind this blueprint to port 5443 separately from the
main app (port 80). Only port 5443 should be open to other zone node IPs.
[SECURITY PARTNER]: extract client cert fingerprint from the SSL context
and pass to provide_student_record() for verification.
"""
from flask import Blueprint, request, jsonify, current_app
from ..services.transfer_service import provide_student_record

transfer_bp = Blueprint('transfer', __name__, url_prefix='/api/transfer')


@transfer_bp.route('/provide', methods=['POST'])
def provide():
    """
    Inbound: another zone is requesting a student record.
    Authenticates the requesting zone via mTLS cert fingerprint.
    """
    data = request.get_json()
    if not data:
        return jsonify({'error': 'No data provided'}), 400

    request_id        = data.get('request_id')
    requesting_zone   = data.get('requesting_zone')
    national_id       = data.get('national_id')
    first_name        = data.get('first_name')
    last_name         = data.get('last_name')
    dob               = data.get('date_of_birth')
    requesting_school = data.get('school_name')
    requesting_user   = data.get('requested_by')

    if not request_id or not requesting_zone:
        return jsonify({'error': 'request_id and requesting_zone are required'}), 400

    if not national_id and not (first_name and last_name and dob):
        return jsonify({'error': 'national_id OR (first_name + last_name + date_of_birth) required'}), 400

    # [SECURITY PARTNER]: extract peer cert fingerprint from mTLS context
    # In production with proper mTLS, Flask/werkzeug exposes the peer cert via:
    #   request.environ.get('SSL_CLIENT_CERT') or similar depending on the WSGI server.
    # For now, accept fingerprint in header (dev mode) — replace with cert extraction.
    peer_cert_fingerprint = request.headers.get('X-Client-Cert-Fingerprint')

    result, status_code, error = provide_student_record(
        request_id          = request_id,
        requesting_zone     = requesting_zone,
        national_id         = national_id,
        first_name          = first_name,
        last_name           = last_name,
        dob_str             = dob,
        requesting_school   = requesting_school,
        requesting_user     = requesting_user,
        peer_cert_fingerprint = peer_cert_fingerprint,
    )

    if error:
        return jsonify({'error': error}), status_code

    return jsonify(result), status_code


@transfer_bp.route('/ping', methods=['GET'])
def ping():
    """
    Zone node health check for peer-to-peer connectivity test.
    Called before a transfer request to verify the peer is reachable.
    """
    zone_code = current_app.config.get('ZONE_CODE', 'UNKNOWN')
    return jsonify({
        'status':    'ok',
        'zone':      zone_code,
        'service':   'SNRA Zone Node',
        'timestamp': __import__('datetime').datetime.utcnow().isoformat(),
    }), 200
