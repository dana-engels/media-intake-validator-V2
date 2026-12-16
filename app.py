import json
import sqlite3
from contextlib import closing
from ipaddress import ip_address
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from flask import Flask, jsonify, request, send_from_directory, url_for

from delivery_policy import evaluate_delivery_policy
from inspection import (
    InspectionTimedOut,
    InspectionToolUnavailable,
    UnsupportedVideo,
    inspect_video,
)

MAX_REQUEST_BYTES = 25 * 1024 * 1024
MAX_ASSET_ID = 2**63 - 1
ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend" / "dist"
# Fixed IDs keep sample links from pointing to a different clip after a reset.
SAMPLES = {
    "color-bars": (1, "color-bars.mp4", "MP4 · H.264"),
    "test-pattern": (2, "test-pattern.mov", "QuickTime MOV · ProRes"),
}


def create_app(database=None, probe=inspect_video, *, sample_demo=False):
    if database is None:
        database = "/tmp/media-intake-demo.sqlite3" if sample_demo else "intake.sqlite3"
    app = Flask(__name__, static_folder=FRONTEND, static_url_path="/ui")
    app.config["MAX_UPLOAD_BYTES"] = MAX_REQUEST_BYTES

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS assets (
                id INTEGER PRIMARY KEY,
                filename TEXT NOT NULL,
                container TEXT NOT NULL,
                video_codec TEXT NOT NULL,
                ruleset TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('ready', 'needs_review')),
                reasons TEXT NOT NULL,
                metadata_source TEXT NOT NULL DEFAULT 'declared'
            )
        """)
        columns = connection.execute("PRAGMA table_info(assets)")
        if not any(column[1] == "metadata_source" for column in columns):
            connection.execute(
                "ALTER TABLE assets ADD COLUMN metadata_source TEXT NOT NULL DEFAULT 'declared'"
            )

    def save_asset(metadata, metadata_source, asset_id=None):
        outcome = evaluate_delivery_policy(
            metadata["container"], metadata["video_codec"]
        )
        with closing(sqlite3.connect(database)) as connection, connection:
            cursor = connection.execute(
                """INSERT INTO assets (id, filename, container, video_codec, ruleset, status, reasons, metadata_source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO NOTHING""",
                (
                    asset_id,
                    metadata["filename"],
                    metadata["container"],
                    metadata["video_codec"],
                    outcome.ruleset,
                    outcome.status,
                    json.dumps(outcome.reasons),
                    metadata_source,
                ),
            )
            inserted = cursor.rowcount == 1
            if asset_id is None:
                asset_id = cursor.lastrowid

        if not inserted:
            return saved_sample_response(asset_id)

        response = jsonify(
            **metadata,
            id=asset_id,
            ruleset=outcome.ruleset,
            status=outcome.status,
            reasons=outcome.reasons,
            metadata_source=metadata_source,
        )
        response.status_code = 201
        response.headers["Location"] = url_for("get_asset", asset_id=asset_id)
        return response

    def saved_sample_response(asset_id):
        response = get_asset(asset_id)
        response.headers["Location"] = url_for("get_asset", asset_id=asset_id)
        return response

    def inspect_asset(path, filename, asset_id=None):
        try:
            container, codec = probe(path)
        except InspectionTimedOut:
            return jsonify(error="Video inspection timed out."), 504
        except InspectionToolUnavailable:
            return jsonify(error="The video inspection tool is unavailable."), 503
        except UnsupportedVideo:
            return jsonify(
                error="Upload a readable MP4 or MOV with one video stream."
                if asset_id is None
                else "This sample could not be read."
            ), 422
        return save_asset(
            {"filename": filename, "container": container, "video_codec": codec},
            "inspected",
            asset_id,
        )

    @app.get("/")
    def browser_workflow():
        if not (FRONTEND / "index.html").is_file():
            return (
                "Build the browser workflow with npm --prefix frontend run build.",
                503,
            )
        return send_from_directory(FRONTEND, "index.html")

    @app.get("/app-config")
    def browser_config():
        return jsonify(
            mode="samples" if sample_demo else "local",
            max_upload_bytes=app.config["MAX_UPLOAD_BYTES"],
            samples=[
                {"key": key, "filename": filename, "format": media_format}
                for key, (_, filename, media_format) in SAMPLES.items()
            ]
            if sample_demo
            else [],
        )

    @app.post("/demo/samples/<key>")
    def inspect_sample(key):
        if not sample_demo or key not in SAMPLES:
            return jsonify(error="Sample not found."), 404
        if request.content_length or request.headers.get("Transfer-Encoding"):
            return jsonify(
                error="Sample inspection does not accept a request body."
            ), 400
        asset_id, filename, _ = SAMPLES[key]
        saved = read_asset(asset_id)
        if saved is not None:
            return saved_sample_response(asset_id)
        return inspect_asset(ROOT / "samples" / filename, filename, asset_id)

    @app.post("/assets")
    def submit_asset():
        if sample_demo:
            return jsonify(error="This demo accepts bundled samples only."), 403
        payload = request.get_json(silent=True)
        fields = ("filename", "container", "video_codec")
        if not isinstance(payload, dict):
            return jsonify(error="Expected a JSON object."), 400

        metadata = {}
        for field in fields:
            value = payload.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > 255:
                return jsonify(
                    error=f"{field} must be a nonempty string of up to 255 characters."
                ), 400
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                return jsonify(error=f"{field} must contain valid Unicode text."), 400
            metadata[field] = value.strip()

        for field in ("container", "video_codec"):
            metadata[field] = metadata[field].lower()

        return save_asset(metadata, "declared")

    @app.post("/assets/inspect")
    def submit_video():
        if sample_demo:
            return jsonify(error="This demo accepts bundled samples only."), 403
        try:
            is_local = ip_address(request.remote_addr or "").is_loopback
        except ValueError:
            is_local = False
        if not is_local:
            return jsonify(error="Video uploads are only accepted over localhost."), 403

        request.max_content_length = app.config["MAX_UPLOAD_BYTES"]
        files = list(request.files.items(multi=True))
        if len(files) != 1 or files[0][0] != "file":
            return jsonify(error="Upload exactly one video in the file field."), 400
        upload = files[0][1]
        filename = PurePosixPath(
            (upload.filename or "").replace("\\", "/")
        ).name.strip()
        if not filename or len(filename) > 255:
            return jsonify(error="Provide a filename of up to 255 characters."), 400

        with TemporaryDirectory(prefix="media-intake-") as directory:
            path = Path(directory) / "video"
            upload.save(path)
            return inspect_asset(path, filename)

    @app.errorhandler(413)
    def upload_too_large(_):
        return jsonify(error="Request exceeds the configured size limit."), 413

    def read_asset(asset_id):
        if asset_id > MAX_ASSET_ID:
            return None
        with closing(sqlite3.connect(database)) as connection:
            connection.row_factory = sqlite3.Row
            asset = connection.execute(
                """SELECT id, filename, container, video_codec, ruleset, status, reasons, metadata_source
                   FROM assets WHERE id = ?""",
                (asset_id,),
            ).fetchone()

        if asset is None:
            return None
        result = dict(asset)
        result["reasons"] = json.loads(result["reasons"])
        return result

    @app.get("/assets/<int:asset_id>")
    def get_asset(asset_id):
        asset = read_asset(asset_id)
        if asset is None:
            return jsonify(error="Asset not found."), 404
        return jsonify(asset)

    return app


def create_sample_demo():
    return create_app(sample_demo=True)
