"""AI Engine — Google Gemini integration for chat-with-data, insights, and chart suggestions."""

import json
import logging
import re

logger = logging.getLogger(__name__)


def _get_model(model_name=None):
    """Lazy-load Gemini model so the module can be imported without the key."""
    from flask import current_app
    try:
        import google.generativeai as genai
    except ImportError:
        raise RuntimeError("google-generativeai package not installed — run: pip install google-generativeai")

    api_key = current_app.config.get("GEMINI_API_KEY", "")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not configured")

    genai.configure(api_key=api_key)
    name = model_name or current_app.config.get("GEMINI_MODEL", "gemini-2.0-flash")
    return genai.GenerativeModel(name)


# ---------------------------------------------------------------------------
# 1. Generate a pandas query from natural language
# ---------------------------------------------------------------------------

_QUERY_SYSTEM_PROMPT = """You are a data analyst assistant. The user has a pandas DataFrame called `df`.

Given the user's question and the DataFrame schema, generate a SINGLE Python expression
that uses pandas to answer the question. Return ONLY the Python expression, nothing else.

Rules:
- The expression must start with `df` (e.g. `df.groupby(...)`, `df[...]`, `df.describe()`)
- Use only pandas operations: groupby, sort_values, head, tail, mean, sum, count, value_counts, nlargest, nsmallest, query, etc.
- Do NOT use exec, eval, import, open, os, sys, subprocess, or any dangerous functions
- Do NOT define functions or classes
- Do NOT use multiple statements (no semicolons, no newlines)
- Column names are case-sensitive — use exactly as provided
- If the user asks for "top N", use .head(N) or .nlargest(N, col)
- Return at most 50 rows
- For aggregations, always reset_index() so the result is a clean DataFrame

Schema:
{schema}

Sample data (first 3 rows):
{sample}
"""


def generate_data_query(user_message: str, schema: list[dict], sample_data: list[dict]) -> str:
    """Convert a natural language question into a pandas expression."""
    model = _get_model()

    schema_str = json.dumps(schema, indent=2)
    sample_str = json.dumps(sample_data[:3], indent=2)

    prompt = _QUERY_SYSTEM_PROMPT.format(schema=schema_str, sample=sample_str)
    prompt += f"\n\nUser question: {user_message}"

    response = model.generate_content(
        prompt,
        generation_config={
            "temperature": 0.1,
            "max_output_tokens": 300,
        },
    )

    raw = response.text.strip()
    # Strip markdown code fences if present
    raw = re.sub(r"^```(?:python)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    return raw.strip()


# ---------------------------------------------------------------------------
# 2. Generate insight text from query results
# ---------------------------------------------------------------------------

_INSIGHT_SYSTEM_PROMPT = """You are a data insights assistant. Given a user question and the resulting data,
provide a clear, concise insight in 2-4 sentences. Highlight key findings, trends, or notable values.
Use specific numbers from the data. Be professional but conversational."""


def generate_insight(user_question: str, data: list[dict], columns: list[str]) -> str:
    """Generate a human-readable insight from query results."""
    model = _get_model()

    # Limit data sent to AI
    data_preview = data[:20]

    prompt = (
        f"{_INSIGHT_SYSTEM_PROMPT}\n\n"
        f"Question: {user_question}\n\n"
        f"Columns: {columns}\n\n"
        f"Data:\n{json.dumps(data_preview, indent=2, default=str)}"
    )

    response = model.generate_content(
        prompt,
        generation_config={
            "temperature": 0.3,
            "max_output_tokens": 400,
        },
    )

    return response.text.strip()


# ---------------------------------------------------------------------------
# 3. Suggest chart type + config
# ---------------------------------------------------------------------------

_CHART_SYSTEM_PROMPT = """You are a data visualization expert. Given data columns and sample values,
suggest the best chart type and configuration.

Return ONLY valid JSON (no markdown, no code fences) in this exact format:
{
  "chartType": "bar" | "line" | "pie" | "doughnut" | "scatter" | "polarArea",
  "xColumn": "column_name_for_x_axis",
  "yColumn": "column_name_for_y_axis",
  "title": "Short descriptive title",
  "reasoning": "Brief reason for chart choice"
}

Rules:
- For categorical vs numeric data: use bar or pie
- For time series: use line
- For two numeric columns: use scatter
- For proportions/percentages: use pie or doughnut
- Pick columns that best answer the user's question
"""


def suggest_chart(user_question: str, columns: list[str], data: list[dict]) -> dict | None:
    """Suggest a chart configuration for the given data."""
    try:
        model = _get_model()
        sample = data[:5]

        prompt = (
            f"{_CHART_SYSTEM_PROMPT}\n\n"
            f"Question: {user_question}\n"
            f"Columns: {columns}\n"
            f"Sample data:\n{json.dumps(sample, indent=2, default=str)}"
        )

        response = model.generate_content(
            prompt,
            generation_config={
                "temperature": 0.2,
                "max_output_tokens": 300,
            },
        )

        raw = response.text.strip()
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
        return json.loads(raw)
    except Exception:
        logger.warning("Chart suggestion failed, using fallback")
        return None


# ---------------------------------------------------------------------------
# 4. Auto-generate insights for a dataset (Phase 4)
# ---------------------------------------------------------------------------

_AUTO_INSIGHTS_PROMPT = """You are a senior data analyst. Analyze the dataset summary below and produce
5-8 key insights. Each insight should be a JSON object.

Return ONLY valid JSON array (no markdown, no code fences):
[
  {
    "title": "Concise finding title",
    "description": "2-3 sentence explanation with specific numbers",
    "type": "trend" | "outlier" | "correlation" | "distribution" | "comparison" | "summary",
    "importance": "high" | "medium" | "low",
    "relatedColumns": ["col1", "col2"]
  }
]

Be specific. Use actual numbers from the summary. Identify:
- Trends (increasing/decreasing patterns)
- Outliers (extreme values)
- Correlations (relationships between columns)
- Distributions (skewness, concentration)
- Notable comparisons
"""


def generate_auto_insights(summary: dict, columns: list[dict], sample_data: list[dict]) -> list[dict]:
    """Generate automatic insights from dataset summary statistics."""
    model = _get_model()

    prompt = (
        f"{_AUTO_INSIGHTS_PROMPT}\n\n"
        f"Dataset Summary:\n{json.dumps(summary, indent=2, default=str)}\n\n"
        f"Columns:\n{json.dumps(columns, indent=2)}\n\n"
        f"Sample Data (first 5 rows):\n{json.dumps(sample_data[:5], indent=2, default=str)}"
    )

    response = model.generate_content(
        prompt,
        generation_config={
            "temperature": 0.3,
            "max_output_tokens": 1500,
        },
    )

    raw = response.text.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Failed to parse auto-insights JSON")
        return [{"title": "Analysis Complete", "description": raw[:500],
                 "type": "summary", "importance": "medium", "relatedColumns": []}]
