"""RISE: Remedial Classes app for Ramaiah Institute of Technology."""
import os
import secrets

from flask import Flask

from . import config, db

__version__ = "1.0.0"


def _secret_key():
    path = os.path.join(config.data_dir(), "secret.key")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(secrets.token_hex(32))
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


def create_app():
    base = config.bundle_dir()
    app = Flask(__name__, template_folder=os.path.join(base, "templates"),
                static_folder=os.path.join(base, "static"))
    app.config["SECRET_KEY"] = _secret_key()
    app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"  # forms from other websites cannot use the sign-in
    db.init_db()
    app.teardown_appcontext(db.close_db)

    from .faculty_site import bp as fac_bp
    from .views import bp
    app.register_blueprint(fac_bp)
    app.register_blueprint(bp)

    if config.demo_mode():
        from . import demo
        demo.seed_if_empty()

    @app.context_processor
    def globals_():
        return {"config": config, "demo": config.demo_mode(), "test_site": config.test_site(), "version": __version__}

    return app
