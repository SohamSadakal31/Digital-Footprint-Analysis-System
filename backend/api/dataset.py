"""Dataset API — Upload, clean, and analyze datasets."""

import io
import json
import logging
import os

import pandas as pd
from flask import Blueprint, current_app, g, jsonify, request
from auth.middleware import require_auth
from database import Dataset, db

dataset_bp = Blueprint("dataset", __name__, url_prefix="/api/dataset")
logger = logging.getLogger(__name__)


def _ensure_upload_dir():
    folder = current_app.config.get("UPLOAD_FOLDER", "uploads")
    os.makedirs(folder, exist_ok=True)
    return folder


def _detect_dtype(series: pd.Series) -> str:
    """Classify a pandas Series into a human-friendly type."""
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_integer_dtype(series):
        return "integer"
    if pd.api.types.is_float_dtype(series):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"

    # Try to parse as datetime
    try:
        pd.to_datetime(series.dropna().head(20))
        return "datetime"
    except (ValueError, TypeError):
        pass

    # Check if categorical (few unique values relative to total)
    nunique = series.nunique()
    if 0 < nunique <= 20 and nunique / max(len(series), 1) < 0.3:
        return "categorical"

    return "text"


def _generate_column_summary(df: pd.DataFrame) -> list[dict]:
    """Generate per-column summary metadata."""
    columns = []
    for col in df.columns:
        series = df[col]
        dtype = _detect_dtype(series)
        info = {
            "name": col,
            "dtype": dtype,
            "missing_count": int(series.isna().sum()),
            "missing_pct": round(float(series.isna().mean()) * 100, 1),
            "unique_count": int(series.nunique()),
        }

        if dtype in ("integer", "float"):
            desc = series.describe()
            info.update({
                "min": _safe_num(desc.get("min")),
                "max": _safe_num(desc.get("max")),
                "mean": _safe_num(desc.get("mean")),
                "median": _safe_num(series.median()),
                "std": _safe_num(desc.get("std")),
            })
        elif dtype == "categorical":
            top_values = series.value_counts().head(10).to_dict()
            info["top_values"] = {str(k): int(v) for k, v in top_values.items()}

        columns.append(info)
    return columns


def _generate_summary_stats(df: pd.DataFrame, column_info: list[dict]) -> dict:
    """Generate dataset-level summary statistics."""
    numeric_cols = [c["name"] for c in column_info if c["dtype"] in ("integer", "float")]
    categorical_cols = [c["name"] for c in column_info if c["dtype"] == "categorical"]

    summary = {
        "total_rows": len(df),
        "total_columns": len(df.columns),
        "total_missing": int(df.isna().sum().sum()),
        "total_duplicates": int(df.duplicated().sum()),
        "numeric_columns": len(numeric_cols),
        "categorical_columns": len(categorical_cols),
        "memory_usage_bytes": int(df.memory_usage(deep=True).sum()),
    }

    # Correlation matrix for numeric columns
    if len(numeric_cols) >= 2:
        try:
            corr = df[numeric_cols].corr()
            # Find top correlations (excluding self-correlation)
            correlations = []
            for i, col1 in enumerate(numeric_cols):
                for col2 in numeric_cols[i + 1:]:
                    val = corr.loc[col1, col2]
                    if pd.notna(val) and abs(val) > 0.3:
                        correlations.append({
                            "col1": col1, "col2": col2,
                            "value": round(float(val), 3),
                        })
            correlations.sort(key=lambda x: abs(x["value"]), reverse=True)
            summary["top_correlations"] = correlations[:10]
        except Exception:
            summary["top_correlations"] = []

    return summary


def _safe_num(val):
    """Convert numpy/pandas numbers to native Python for JSON serialization."""
    if val is None or (hasattr(val, '__class__') and 'nat' in str(type(val)).lower()):
        return None
    try:
        f = float(val)
        return round(f, 4) if f != int(f) else int(f)
    except (TypeError, ValueError):
        return None


def _clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Auto-clean a DataFrame: strip whitespace, remove full-empty rows/cols."""
    # Strip string column whitespace
    for col in df.select_dtypes(include=["object"]).columns:
        df[col] = df[col].str.strip()

    # Drop columns that are entirely empty
    df = df.dropna(axis=1, how="all")

    # Drop rows that are entirely empty
    df = df.dropna(axis=0, how="all")

    # Try to convert numeric-looking string columns
    for col in df.select_dtypes(include=["object"]).columns:
        try:
            converted = pd.to_numeric(df[col], errors="coerce")
            if converted.notna().sum() / max(len(df), 1) > 0.5:
                df[col] = converted
        except Exception:
            pass

    return df


def _df_to_json_rows(df: pd.DataFrame, max_rows: int = 10000) -> list[dict]:
    """Convert DataFrame to list of dicts, handling numpy types."""
    subset = df.head(max_rows)
    # Use pandas to_dict which handles type conversion
    records = json.loads(subset.to_json(orient="records", date_format="iso", default_handler=str))
    return records


@dataset_bp.route("/upload", methods=["POST"])
@require_auth
def upload_dataset():
    """Upload and process a CSV or Excel file."""
    if "file" not in request.files:
        return jsonify({"error": "No file provided"}), 400

    file = request.files["file"]
    if not file.filename:
        return jsonify({"error": "Empty filename"}), 400

    filename = file.filename.lower()
    if not filename.endswith((".csv", ".xlsx", ".xls")):
        return jsonify({"error": "Only CSV and Excel files are supported"}), 400

    max_size = current_app.config.get("MAX_UPLOAD_SIZE_MB", 16) * 1024 * 1024
    max_rows = current_app.config.get("MAX_DATASET_ROWS", 10000)

    try:
        file_bytes = file.read()
        if len(file_bytes) > max_size:
            return jsonify({"error": f"File too large (max {max_size // (1024*1024)}MB)"}), 400

        # Parse file
        if filename.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(file_bytes), nrows=max_rows)
        else:
            df = pd.read_excel(io.BytesIO(file_bytes), nrows=max_rows)

        if df.empty:
            return jsonify({"error": "File contains no data"}), 400

        # Clean
        df = _clean_dataframe(df)

        # Analyze
        column_info = _generate_column_summary(df)
        summary = _generate_summary_stats(df, column_info)
        data_rows = _df_to_json_rows(df, max_rows)

        # Custom name from form or filename
        name = request.form.get("name", "").strip()
        if not name:
            name = os.path.splitext(file.filename)[0]

        description = request.form.get("description", "").strip()

        # Store in database
        dataset = Dataset(
            user_id=g.current_user.id,
            name=name,
            original_filename=file.filename,
            description=description or None,
            row_count=len(df),
            column_count=len(df.columns),
            columns_json=json.dumps(column_info),
            summary_json=json.dumps(summary, default=str),
            data_json=json.dumps(data_rows, default=str),
            file_size_bytes=len(file_bytes),
            upload_status="ready",
        )
        db.session.add(dataset)
        db.session.commit()

        return jsonify({
            "message": "Dataset uploaded and processed successfully",
            "dataset": dataset.to_dict(),
        }), 201

    except Exception as e:
        logger.exception("Dataset upload failed")
        return jsonify({"error": f"Failed to process file: {str(e)}"}), 500


@dataset_bp.route("/list", methods=["GET"])
@require_auth
def list_datasets():
    """List all datasets for the current user."""
    datasets = Dataset.query.filter_by(user_id=g.current_user.id)\
        .order_by(Dataset.created_at.desc()).all()
    return jsonify({
        "datasets": [d.to_dict() for d in datasets],
        "total": len(datasets),
    }), 200


@dataset_bp.route("/<int:dataset_id>", methods=["GET"])
@require_auth
def get_dataset(dataset_id):
    """Get dataset details including summary stats."""
    dataset = Dataset.query.filter_by(id=dataset_id, user_id=g.current_user.id).first()
    if not dataset:
        return jsonify({"error": "Dataset not found"}), 404
    return jsonify({"dataset": dataset.to_dict()}), 200


@dataset_bp.route("/<int:dataset_id>/data", methods=["GET"])
@require_auth
def get_dataset_data(dataset_id):
    """Get paginated dataset rows."""
    dataset = Dataset.query.filter_by(id=dataset_id, user_id=g.current_user.id).first()
    if not dataset:
        return jsonify({"error": "Dataset not found"}), 404

    page = request.args.get("page", 1, type=int)
    page_size = request.args.get("page_size", 50, type=int)
    page_size = min(page_size, 200)

    all_data = json.loads(dataset.data_json) if dataset.data_json else []
    total = len(all_data)
    start = (page - 1) * page_size
    end = start + page_size
    page_data = all_data[start:end]

    return jsonify({
        "data": page_data,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size,
    }), 200


@dataset_bp.route("/<int:dataset_id>", methods=["DELETE"])
@require_auth
def delete_dataset(dataset_id):
    """Delete a dataset and all associated chat history."""
    dataset = Dataset.query.filter_by(id=dataset_id, user_id=g.current_user.id).first()
    if not dataset:
        return jsonify({"error": "Dataset not found"}), 404

    db.session.delete(dataset)
    db.session.commit()
    return jsonify({"message": "Dataset deleted successfully"}), 200
