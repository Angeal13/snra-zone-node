# zone_node/sync/sync_agent.py
"""
Zone Node Sync Agent.
Runs as a scheduled job (cron or systemd timer).
Pushes unsynced local records to the Ministry Central server.

[NETWORK ENGINEER]:
  - Schedule: nightly at 02:00 local time (low traffic window)
  - Retry: 3 attempts with exponential backoff before alerting
  - Connectivity check before attempting sync
  - If central unreachable: log failure, retry next window
  - VPN tunnel should be established before this script runs

Usage:
  python sync_agent.py            # Run once
  python sync_agent.py --watch    # Run on schedule (every 6h)
"""
import os
import sys
import time
import json
import logging
import argparse
import requests
from datetime import datetime

# Add parent to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [SYNC] %(levelname)s %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('logs/sync.log'),
    ]
)
log = logging.getLogger('sync_agent')

CENTRAL_API_URL = os.environ.get('CENTRAL_API_URL', 'http://192.168.1.10:5000')
ZONE_CODE       = os.environ.get('ZONE_CODE',       'BIO')
ZONE_API_KEY    = os.environ.get('ZONE_API_KEY',    'REPLACE_WITH_ZONE_KEY')
SYNC_TIMEOUT    = int(os.environ.get('SYNC_TIMEOUT_SEC', 30))
MAX_RETRIES     = 3


def check_central_reachable() -> bool:
    """Ping central server health endpoint."""
    try:
        r = requests.get(f"{CENTRAL_API_URL}/health", timeout=5)
        return r.status_code == 200
    except Exception as e:
        log.warning(f"Central unreachable: {e}")
        return False


def get_unsynced_records(db_session, models) -> dict:
    """Collect all records not yet synced to central."""
    students    = models['Student'].query.filter_by(synced_to_central=False).all()
    enrollments = models['Enrollment'].query.filter_by(synced_to_central=False).all()
    grades      = models['Grade'].query.filter_by(synced_to_central=False).all()

    return {
        'students': [_student_to_sync(s) for s in students],
        'grades':   [_grade_to_sync(g)   for g in grades],
    }


def _student_to_sync(s) -> dict:
    return {
        'national_id':   s.national_id,
        'first_name':    s.first_name,
        'last_name':     s.last_name,
        'middle_name':   s.middle_name,
        'date_of_birth': s.date_of_birth.isoformat() if s.date_of_birth else None,
        'gender':        s.gender,
        'nationality':   s.nationality,
        'guardian_name': s.guardian_name,
        'guardian_phone':s.guardian_phone,
        'home_address':  s.home_address,
        'has_iep':       s.has_iep,
    }


def _grade_to_sync(g) -> dict:
    return {
        'id':               g.id,
        'enrollment_id':    g.enrollment_id,
        'course_id':        g.course_id,
        'grading_period_id':g.grading_period_id,
        'score':            g.score,
        'classwork_score':  g.classwork_score,
        'exam_score':       g.exam_score,
        'letter_grade':     g.letter_grade,
        'gpa_points':       g.gpa_points,
        'final_score':      g.final_score,
        'final_letter':     g.final_letter,
        'credits_earned':   g.credits_earned,
        'is_passing':       g.is_passing,
        'teacher_comment':  g.teacher_comment,
    }


def push_to_central(payload: dict) -> dict:
    """Send unsynced records to central. Returns response dict."""
    headers = {
        'Content-Type':  'application/json',
        'X-Zone-Code':   ZONE_CODE,
        'X-Zone-API-Key': ZONE_API_KEY,
    }
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = requests.post(
                f"{CENTRAL_API_URL}/api/sync/push",
                headers=headers,
                json=payload,
                timeout=SYNC_TIMEOUT,
            )
            r.raise_for_status()
            return r.json()
        except requests.exceptions.Timeout:
            log.warning(f"Attempt {attempt}/{MAX_RETRIES}: Timeout")
        except requests.exceptions.ConnectionError as e:
            log.warning(f"Attempt {attempt}/{MAX_RETRIES}: Connection error: {e}")
        except requests.exceptions.HTTPError as e:
            log.error(f"Attempt {attempt}/{MAX_RETRIES}: HTTP error {e.response.status_code}: {e.response.text}")
            break  # Don't retry on 4xx
        if attempt < MAX_RETRIES:
            wait = 2 ** attempt
            log.info(f"Retrying in {wait}s...")
            time.sleep(wait)

    raise RuntimeError(f"Failed to push to central after {MAX_RETRIES} attempts")


def mark_synced(db_session, models, result: dict):
    """Mark successfully synced records."""
    # On success: mark all unsynced records as synced
    if result.get('status') in ('success', 'partial'):
        for model_name in ('Student', 'Grade'):
            models[model_name].query.filter_by(
                synced_to_central=False
            ).update({'synced_to_central': True})
        db_session.commit()
        log.info(f"Marked records as synced. Processed: {result.get('processed', 0)}, "
                 f"Conflicts: {result.get('conflicts', 0)}")
        if result.get('errors'):
            log.warning(f"Sync partial errors: {result['errors']}")


def run_sync():
    """Main sync routine."""
    log.info(f"=== SNRA Zone Sync — Zone: {ZONE_CODE} ===")
    log.info(f"Central: {CENTRAL_API_URL}")

    if not check_central_reachable():
        log.warning("Central server unreachable. Sync skipped. Will retry next scheduled run.")
        return False

    # Import Flask app context for DB access
    from app import create_app
    from app.models import LocalStudent, LocalGrade, LocalEnrollment

    app = create_app()
    with app.app_context():
        from app.models import db
        models = {
            'Student':    LocalStudent,
            'Grade':      LocalGrade,
            'Enrollment': LocalEnrollment,
        }

        payload = get_unsynced_records(db.session, models)
        total   = len(payload['students']) + len(payload['grades'])

        if total == 0:
            log.info("Nothing to sync. All records are up to date.")
            return True

        log.info(f"Syncing {len(payload['students'])} students, {len(payload['grades'])} grades...")

        try:
            result = push_to_central(payload)
            mark_synced(db.session, models, result)
            log.info(f"Sync complete. Duration: {result.get('duration_ms', '?')}ms")
            return True
        except RuntimeError as e:
            log.error(f"Sync failed: {e}")
            return False


def run_watch(interval_hours: int = 6):
    """Run sync on a schedule."""
    log.info(f"Sync agent started. Interval: every {interval_hours}h")
    while True:
        run_sync()
        next_run = datetime.utcnow().__class__.utcnow(datetime) if False else \
                   __import__('datetime').datetime.utcnow() + \
                   __import__('datetime').timedelta(hours=interval_hours)
        log.info(f"Next sync at: {next_run.strftime('%Y-%m-%d %H:%M UTC')}")
        time.sleep(interval_hours * 3600)


if __name__ == '__main__':
    os.makedirs('logs', exist_ok=True)
    parser = argparse.ArgumentParser(description='SNRA Zone Sync Agent')
    parser.add_argument('--watch', action='store_true', help='Run on schedule')
    parser.add_argument('--interval', type=int, default=6, help='Hours between syncs')
    args = parser.parse_args()

    if args.watch:
        run_watch(args.interval)
    else:
        success = run_sync()
        sys.exit(0 if success else 1)
