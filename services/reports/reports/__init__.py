"""Northgate reports service: report templates, rendering, exports and share links."""
from __future__ import annotations

import logging

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from reports import api, settings, views


def create_app() -> Flask:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    app.config["REPORTS"] = settings.load()
    app.json.sort_keys = False
    app.register_blueprint(views.bp)
    api.init_app(app)

    @app.errorhandler(HTTPException)
    def http_error(exc: HTTPException):
        if request.path.startswith("/share/"):
            return views.share_error(exc.code or 500, "This page is not available.")
        return jsonify(error=exc.description), exc.code

    @app.errorhandler(Exception)
    def server_error(exc: Exception):
        app.logger.exception("unhandled error on %s", request.path)
        return jsonify(error="internal error"), 500

    return app
