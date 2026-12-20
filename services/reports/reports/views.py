"""HTTP endpoints used by the staff portal and the depot's own tools."""
from __future__ import annotations

import csv
import io
import logging

from flask import Blueprint, Response, abort, current_app, jsonify, request

from reports import db, params, rendering, sharing, store

log = logging.getLogger(__name__)
bp = Blueprint("views", __name__)


@bp.get("/healthz")
def healthz():
    return Response("ok\n", mimetype="text/plain")


@bp.get("/")
def index():
    return jsonify(
        service=current_app.config["REPORTS"]["service_name"],
        endpoints=["GET /templates", "GET /templates/<name>", "POST /templates", "POST /render", "GET /saved",
                   "GET /share/<token>", "GET /exports/customers.csv", "GET /api/v1/... (X-Api-Key)"],
    )


@bp.get("/templates")
def list_templates():
    return jsonify(store.listing())


@bp.get("/templates/<name>")
def get_template(name: str):
    source = store.read(name)
    if source is None:
        abort(404, "no such template")
    return jsonify(name=name, title=store.title_of(name, source), source=source)


@bp.post("/templates")
def save_template():
    body = request.get_json(silent=True) or {}
    name, source = str(body.get("name", "")), body.get("source")
    if not store.valid(name):
        abort(400, "template names use lower-case letters, digits and dashes")
    if not isinstance(source, str) or len(source) > 20000:
        abort(400, "source must be text of up to 20000 characters")
    created = store.read(name) is None
    store.write(name, source)
    log.info("template %s %s", name, "created" if created else "updated")
    return jsonify(name=name, title=store.title_of(name, source)), 201 if created else 200


@bp.post("/render")
def render():
    body = request.get_json(silent=True) or {}
    name = str(body.get("template", ""))
    if not store.valid(name):
        abort(400, "unknown template")
    if isinstance(body.get("params"), dict):
        chosen = params.normalise(body["params"])
        params.remember(name, chosen)
    else:
        chosen = params.normalise(params.recall(name))
    try:
        html = rendering.render(name, chosen)
    except LookupError:
        abort(404, "no such template")
    return Response(html, mimetype="text/html")


@bp.get("/saved")
def saved():
    rows = db.query("SELECT id, title, owner_email, created_at FROM saved_reports WHERE shared ORDER BY id")
    return jsonify([{"id": r["id"], "title": r["title"], "owner": r["owner_email"],
                     "created_at": r["created_at"].date().isoformat(),
                     "share": "/share/" + sharing.issue(r["id"], r["owner_email"])} for r in rows])


def share_error(status: int, message: str):
    return Response(rendering.page("message", title="Shared report", message=message), status=status, mimetype="text/html")


@bp.get("/share/<token>")
def share(token: str):
    try:
        report_id, owner = sharing.open_link(token)
    except sharing.DamagedLink:
        return share_error(400, "This share link is damaged. Ask the sender for a new one.")
    except sharing.InvalidLink:
        return share_error(404, "This shared report is not available.")
    rows = db.query("SELECT title, body, owner_email, created_at FROM saved_reports WHERE id = %s AND owner_email = %s",
                    (report_id, owner))
    if not rows:
        return share_error(404, "This shared report is not available.")
    r = rows[0]
    html = rendering.page("shared", title=r["title"], body=r["body"], owner=r["owner_email"],
                          created=r["created_at"].date().isoformat())
    return Response(html, mimetype="text/html")


@bp.get("/exports/customers.csv")
def customers_csv():
    rows = db.query("SELECT id, full_name, email, phone, city, loyalty_tier, joined_at FROM customers ORDER BY id")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["id", "name", "email", "phone", "city", "tier", "joined"])
    for r in rows:
        writer.writerow([r["id"], r["full_name"], r["email"], r["phone"] or "", r["city"] or "", r["loyalty_tier"],
                         r["joined_at"].date().isoformat()])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=customers.csv"})
