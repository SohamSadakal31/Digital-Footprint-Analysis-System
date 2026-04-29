"""Risk history API — serves trend data for dashboard charts."""

import logging

from flask import Blueprint, jsonify

from auth.middleware import require_auth
from database import ScanRiskHistory

history_bp = Blueprint("history", __name__, url_prefix="/api/history")
logger = logging.getLogger(__name__)


@history_bp.route("/<username>/trend", methods=["GET"])
@require_auth
def get_risk_trend(username):
    """Return risk score history for a given username (last 50 entries)."""
    entries = (
        ScanRiskHistory.query
        .filter_by(target_username=username)
        .order_by(ScanRiskHistory.timestamp.desc())
        .limit(50)
        .all()
    )

    # Reverse to chronological order
    entries.reverse()

    return jsonify({
        "username": username,
        "trend": [e.to_dict() for e in entries],
        "total": len(entries),
    })


@history_bp.route("/recent", methods=["GET"])
@require_auth
def get_recent_history():
    """Return the most recent risk history entries across all targets."""
    entries = (
        ScanRiskHistory.query
        .order_by(ScanRiskHistory.timestamp.desc())
        .limit(20)
        .all()
    )

    return jsonify({
        "entries": [e.to_dict() for e in entries],
        "total": len(entries),
    })
