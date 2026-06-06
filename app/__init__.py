# zone_node/app/__init__.py
import os
from flask import Flask
from flask_cors import CORS
from .models import db
from .routes.auth_routes   import auth_bp
from .routes.school_routes import school_bp
from .routes.grade_routes  import grades_bp
from .routes.transfer_routes import transfer_bp


def create_app() -> Flask:
    app = Flask(__name__, static_folder='../static')

    app.config['SECRET_KEY']     = os.environ.get('SECRET_KEY',     'zone-secret-CHANGE-ME')
    app.config['JWT_SECRET_KEY'] = os.environ.get('JWT_SECRET_KEY', 'zone-jwt-CHANGE-ME')
    app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
        'DATABASE_URL',
        f"sqlite:///{os.path.abspath('data/zone.db')}"
    )
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024
    app.config['ZONE_CODE']         = os.environ.get('ZONE_CODE', 'BIO')
    app.config['ZONE_NAME']         = os.environ.get('ZONE_NAME', 'Bioko')
    app.config['CENTRAL_API_URL']   = os.environ.get('CENTRAL_API_URL', 'http://192.168.1.10:5000')
    app.config['ZONE_API_KEY']      = os.environ.get('ZONE_API_KEY', 'REPLACE')
    app.config['TRANSFER_PORT']     = int(os.environ.get('TRANSFER_PORT', 5443))

    db.init_app(app)
    CORS(app)

    app.register_blueprint(auth_bp)
    app.register_blueprint(school_bp)
    app.register_blueprint(grades_bp)
    app.register_blueprint(transfer_bp)

    @app.route('/health')
    def health():
        return {
            'status':  'ok',
            'zone':    app.config['ZONE_CODE'],
            'service': 'SNRA Zone Node',
        }, 200

    with app.app_context():
        db.create_all()
        _seed_defaults(app)

    return app


def _seed_defaults(app):
    from .models import LocalAcademicYear
    from datetime import date
    if LocalAcademicYear.query.count() == 0:
        ay = LocalAcademicYear(
            label='2024-2025', is_current=True,
            start_date=date(2024, 9, 1), end_date=date(2025, 6, 30)
        )
        db.session.add(ay)
        db.session.commit()
        app.logger.info(f"Seeded academic year 2024-2025 for zone {app.config['ZONE_CODE']}")
