"""Chat API — AI-powered chat-with-your-data interface."""

import json
import logging
import re

import pandas as pd
from flask import Blueprint, current_app, g, jsonify, request
from auth.middleware import require_auth
from database import ChatMessage, Dataset, db

chat_bp = Blueprint("chat", __name__, url_prefix="/api/chat")
logger = logging.getLogger(__name__)

# Dangerous patterns that must NEVER appear in generated code
_FORBIDDEN_PATTERNS = [
    r"\bimport\b", r"\bexec\b", r"\beval\b", r"\bopen\b",
    r"\b__\b", r"\bos\b", r"\bsys\b", r"\bsubprocess\b",
    r"\bglobals\b", r"\blocals\b", r"\bcompile\b",
    r"\bgetattr\b", r"\bsetattr\b", r"\bdelattr\b",
    r"\bbreakpoint\b", r"\bexit\b", r"\bquit\b",
]


def _is_safe_expression(expr: str) -> bool:
    """Validate that a pandas expression is safe to execute."""
    if not expr or not expr.strip().startswith("df"):
        return False
    for pattern in _FORBIDDEN_PATTERNS:
        if re.search(pattern, expr):
            return False
    if ";" in expr or "\n" in expr:
        return False
    return True


def _execute_pandas_query(df: pd.DataFrame, expression: str) -> pd.DataFrame:
    """Safely execute a pandas expression on a DataFrame."""
    # Create a restricted namespace
    namespace = {"df": df, "pd": pd}
    result = eval(expression, {"__builtins__": {}}, namespace)  # noqa: S307

    if isinstance(result, pd.Series):
        result = result.to_frame()
    elif not isinstance(result, pd.DataFrame):
        # Scalar or other result — wrap it
        result = pd.DataFrame({"result": [result]})

    return result.head(50)  # Safety limit


def _df_result_to_json(df: pd.DataFrame) -> list[dict]:
    """Convert DataFrame result to JSON-serializable list of dicts."""
    return json.loads(df.to_json(orient="records", date_format="iso", default_handler=str))


@chat_bp.route("/message", methods=["POST"])
@require_auth
def send_message():
    """Process a chat message and return AI response with data."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "Request body required"}), 400

    message = (data.get("message") or "").strip()
    dataset_id = data.get("dataset_id")

    if not message:
        return jsonify({"error": "Message is required"}), 400
    if not dataset_id:
        return jsonify({"error": "Dataset ID is required"}), 400

    # Check OpenAI config
    if not current_app.config.get("GEMINI_API_KEY"):
        return jsonify({
            "error": "AI features require a Google Gemini API key. Set GEMINI_API_KEY in your .env file."
        }), 503

    # Load dataset
    dataset = Dataset.query.filter_by(id=dataset_id, user_id=g.current_user.id).first()
    if not dataset:
        return jsonify({"error": "Dataset not found"}), 404

    if dataset.upload_status != "ready":
        return jsonify({"error": "Dataset is still processing"}), 400

    # Save user message
    user_msg = ChatMessage(
        user_id=g.current_user.id,
        dataset_id=dataset_id,
        role="user",
        content=message,
    )
    db.session.add(user_msg)
    db.session.commit()

    try:
        from core.ai_engine import generate_data_query, generate_insight, suggest_chart

        # Load data into DataFrame
        raw_data = json.loads(dataset.data_json) if dataset.data_json else []
        schema = json.loads(dataset.columns_json) if dataset.columns_json else []
        df = pd.DataFrame(raw_data)

        # Step 1: Generate pandas query from natural language
        expression = generate_data_query(message, schema, raw_data[:5])
        logger.info("Generated query: %s", expression)

        # Step 2: Validate safety
        if not _is_safe_expression(expression):
            raise ValueError(f"Unsafe expression blocked: {expression}")

        # Step 3: Execute query
        result_df = _execute_pandas_query(df, expression)
        result_data = _df_result_to_json(result_df)
        result_columns = list(result_df.columns)

        # Step 4: Generate insight
        insight = generate_insight(message, result_data, result_columns)

        # Step 5: Suggest chart
        chart_config = suggest_chart(message, result_columns, result_data)

        # Save assistant message
        assistant_msg = ChatMessage(
            user_id=g.current_user.id,
            dataset_id=dataset_id,
            role="assistant",
            content=insight,
            query_generated=expression,
            data_result_json=json.dumps(result_data, default=str),
            chart_config_json=json.dumps(chart_config) if chart_config else None,
        )
        db.session.add(assistant_msg)
        db.session.commit()

        return jsonify({
            "message": {
                "id": assistant_msg.id,
                "role": "assistant",
                "content": insight,
                "query_generated": expression,
                "data_result": result_data,
                "chart_config": chart_config,
                "created_at": assistant_msg.created_at.isoformat(),
            }
        }), 200

    except RuntimeError as e:
        # OpenAI not configured
        error_msg = str(e)
        assistant_msg = ChatMessage(
            user_id=g.current_user.id,
            dataset_id=dataset_id,
            role="assistant",
            content=f"⚠️ {error_msg}",
        )
        db.session.add(assistant_msg)
        db.session.commit()
        return jsonify({"message": assistant_msg.to_dict()}), 200

    except Exception as e:
        logger.exception("Chat processing failed")
        error_content = f"I encountered an error analyzing your data: {str(e)[:200]}"
        assistant_msg = ChatMessage(
            user_id=g.current_user.id,
            dataset_id=dataset_id,
            role="assistant",
            content=error_content,
        )
        db.session.add(assistant_msg)
        db.session.commit()
        return jsonify({"message": assistant_msg.to_dict()}), 200


@chat_bp.route("/history/<int:dataset_id>", methods=["GET"])
@require_auth
def get_chat_history(dataset_id):
    """Get chat history for a dataset."""
    dataset = Dataset.query.filter_by(id=dataset_id, user_id=g.current_user.id).first()
    if not dataset:
        return jsonify({"error": "Dataset not found"}), 404

    messages = ChatMessage.query.filter_by(
        user_id=g.current_user.id,
        dataset_id=dataset_id,
    ).order_by(ChatMessage.created_at.asc()).all()

    return jsonify({
        "messages": [m.to_dict() for m in messages],
        "dataset": dataset.to_dict(),
    }), 200


@chat_bp.route("/history/<int:dataset_id>", methods=["DELETE"])
@require_auth
def clear_chat_history(dataset_id):
    """Clear chat history for a dataset."""
    dataset = Dataset.query.filter_by(id=dataset_id, user_id=g.current_user.id).first()
    if not dataset:
        return jsonify({"error": "Dataset not found"}), 404

    ChatMessage.query.filter_by(
        user_id=g.current_user.id,
        dataset_id=dataset_id,
    ).delete()
    db.session.commit()

    return jsonify({"message": "Chat history cleared"}), 200
