"""Webhook management API — CRUD plus HMAC-signed delivery."""

import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone

import httpx
from flask import Blueprint, g, jsonify, request

from auth.middleware import require_auth
from database import Webhook, db

webhook_bp = Blueprint("webhooks", __name__, url_prefix="/api/webhooks")
logger = logging.getLogger(__name__)


def _sign_payload(payload: dict, secret: str) -> str:
    """Sign a JSON payload with HMAC-SHA256."""
    body = json.dumps(payload, sort_keys=True)
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def fire_webhooks(event_type: str, payload: dict, user_id: int):
    """Dispatch webhooks for a given event type (called from pipeline)."""
    webhooks = Webhook.query.filter_by(user_id=user_id, active=True).all()

    for wh in webhooks:
        events = json.loads(wh.events_json) if wh.events_json else []
        if event_type not in events and "*" not in events:
            continue

        delivery = {
            "event": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }

        signature = _sign_payload(delivery, wh.secret or "")

        try:
            resp = httpx.post(
                wh.url,
                json=delivery,
                headers={
                    "Content-Type": "application/json",
                    "X-DFAS-Signature": f"sha256={signature}",
                    "X-DFAS-Event": event_type,
                },
                timeout=10.0,
            )
            wh.last_triggered = datetime.now(timezone.utc)
            wh.last_status_code = resp.status_code
        except Exception as e:
            logger.warning(f"Webhook delivery failed for {wh.url}: {e}")
            wh.last_status_code = 0

    db.session.commit()


@webhook_bp.route("/", methods=["GET"])
@require_auth
def list_webhooks():
    """List all webhooks for the current user."""
    webhooks = Webhook.query.filter_by(user_id=g.current_user.id).all()
    return jsonify({
        "webhooks": [w.to_dict() for w in webhooks],
        "total": len(webhooks),
    })


@webhook_bp.route("/", methods=["POST"])
@require_auth
def create_webhook():
    """Register a new webhook endpoint."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body required"}), 400

    url = (data.get("url") or "").strip()
    if not url or not url.startswith("http"):
        return jsonify({"error": "A valid URL is required"}), 400

    import secrets
    webhook = Webhook(
        user_id=g.current_user.id,
        url=url,
        secret=data.get("secret") or secrets.token_hex(32),
        events_json=json.dumps(data.get("events", ["scan_complete"])),
        active=True,
    )
    db.session.add(webhook)
    db.session.commit()

    return jsonify({"message": "Webhook created", "webhook": webhook.to_dict()}), 201


@webhook_bp.route("/<int:webhook_id>", methods=["DELETE"])
@require_auth
def delete_webhook(webhook_id):
    """Delete a webhook."""
    webhook = Webhook.query.filter_by(
        id=webhook_id, user_id=g.current_user.id
    ).first()
    if not webhook:
        return jsonify({"error": "Webhook not found"}), 404

    db.session.delete(webhook)
    db.session.commit()
    return jsonify({"message": "Webhook deleted"})


@webhook_bp.route("/<int:webhook_id>/test", methods=["POST"])
@require_auth
def test_webhook(webhook_id):
    """Fire a test event to a webhook."""
    webhook = Webhook.query.filter_by(
        id=webhook_id, user_id=g.current_user.id
    ).first()
    if not webhook:
        return jsonify({"error": "Webhook not found"}), 404

    test_payload = {
        "event": "test",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": {
            "message": "This is a test webhook from DFAS",
            "scan_id": 0,
            "target_username": "test_user",
            "risk_score": 5.0,
        },
    }

    signature = _sign_payload(test_payload, webhook.secret or "")

    try:
        resp = httpx.post(
            webhook.url,
            json=test_payload,
            headers={
                "Content-Type": "application/json",
                "X-DFAS-Signature": f"sha256={signature}",
                "X-DFAS-Event": "test",
            },
            timeout=10.0,
        )
        webhook.last_triggered = datetime.now(timezone.utc)
        webhook.last_status_code = resp.status_code
        db.session.commit()

        return jsonify({
            "message": "Test webhook sent",
            "status_code": resp.status_code,
            "success": 200 <= resp.status_code < 300,
        })
    except Exception as e:
        return jsonify({"error": f"Delivery failed: {str(e)}"}), 502
