"""Tool implementations for the MCP server.

Every tool is a plain Python function that takes a dict of arguments and
returns a JSON-serialisable dict. No third-party packages and no API key
are needed, so the server runs anywhere Python 3.10+ runs.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# --------------------------------------------------------------------------
# 1. Calculator (safe evaluation with the ast module, never eval())
# --------------------------------------------------------------------------

_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_FUNCTIONS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
}

_CONSTANTS = {"pi": math.pi, "e": math.e}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("Exponent too large")
        return _OPERATORS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_eval_node(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        func = _FUNCTIONS.get(node.func.id)
        if func is None:
            raise ValueError(f"Function not allowed: {node.func.id}")
        return func(*[_eval_node(arg) for arg in node.args])
    raise ValueError(f"Expression element not allowed: {type(node).__name__}")


def calculator(arguments: dict) -> dict:
    """Safely evaluate a maths expression such as '(12 + 8) * sqrt(9)'."""
    expression = arguments.get("expression")
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("'expression' must be a non-empty string")
    if len(expression) > 500:
        raise ValueError("Expression too long (max 500 characters)")
    try:
        tree = ast.parse(expression, mode="eval")
        result = _eval_node(tree)
    except ZeroDivisionError:
        raise ValueError("Division by zero")
    except SyntaxError:
        raise ValueError(f"Could not parse expression: {expression!r}")
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    return {"expression": expression, "result": result}


# --------------------------------------------------------------------------
# 2. Document search over the bundled sample documents
# --------------------------------------------------------------------------

_DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "sample_docs"

# Fallback copies so the tool still works if the data folder is missing
# (for example when the code is pasted into a notebook).
_FALLBACK_DOCS = {
    "remote_work_policy.md": (
        "# Remote Work Policy\nEmployees may work remotely up to three days "
        "per week. Core hours are 10:00 to 16:00 Pakistan time. A stable "
        "internet connection and a quiet workspace are required."
    ),
    "leave_policy.md": (
        "# Leave Policy\nFull-time employees receive 20 days of annual "
        "leave, 10 days of sick leave and public holidays. Leave requests "
        "must be submitted at least two weeks in advance."
    ),
    "expense_policy.md": (
        "# Expense Policy\nBusiness expenses under PKR 10,000 can be "
        "approved by a team lead. Receipts are required for every claim "
        "and must be submitted within 30 days."
    ),
}

_STOPWORDS = {
    "the", "a", "an", "is", "are", "to", "of", "and", "or", "in", "on",
    "for", "how", "what", "many", "much", "can", "do", "does", "i", "we",
}


def _load_documents() -> dict[str, str]:
    if _DOCS_DIR.is_dir():
        docs = {
            path.name: path.read_text(encoding="utf-8")
            for path in sorted(_DOCS_DIR.glob("*.md"))
        }
        if docs:
            return docs
    return dict(_FALLBACK_DOCS)


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOPWORDS]


def document_search(arguments: dict) -> dict:
    """Keyword-search the sample policy documents and return best snippets."""
    query = arguments.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError("'query' must be a non-empty string")
    top_k = arguments.get("top_k", 3)
    if not isinstance(top_k, int) or not 1 <= top_k <= 10:
        raise ValueError("'top_k' must be an integer between 1 and 10")

    query_terms = Counter(_tokens(query))
    if not query_terms:
        raise ValueError("Query contains no searchable words")

    scored = []
    for name, text in _load_documents().items():
        doc_terms = Counter(_tokens(text))
        score = sum(doc_terms[term] * count for term, count in query_terms.items())
        if score == 0:
            continue
        # Pick the sentence with the most query-term hits as the snippet.
        sentences = re.split(r"(?<=[.!?])\s+", text.replace("\n", " "))
        snippet = max(
            sentences,
            key=lambda s: sum(s.lower().count(term) for term in query_terms),
        ).strip()
        scored.append({"document": name, "score": score, "snippet": snippet})

    scored.sort(key=lambda item: item["score"], reverse=True)
    return {"query": query, "results": scored[:top_k]}


# --------------------------------------------------------------------------
# 3. Unit converter (length, mass, temperature)
# --------------------------------------------------------------------------

_LENGTH_TO_METRES = {
    "mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0,
    "inch": 0.0254, "ft": 0.3048, "yard": 0.9144, "mile": 1609.344,
}
_MASS_TO_KG = {
    "g": 0.001, "kg": 1.0, "tonne": 1000.0,
    "lb": 0.45359237, "oz": 0.028349523125,
}
_TEMPERATURE_UNITS = {"celsius", "fahrenheit", "kelvin"}


def _to_celsius(value: float, unit: str) -> float:
    if unit == "celsius":
        return value
    if unit == "fahrenheit":
        return (value - 32) * 5 / 9
    return value - 273.15  # kelvin


def _from_celsius(value: float, unit: str) -> float:
    if unit == "celsius":
        return value
    if unit == "fahrenheit":
        return value * 9 / 5 + 32
    return value + 273.15  # kelvin


def unit_converter(arguments: dict) -> dict:
    """Convert a value between length, mass or temperature units."""
    value = arguments.get("value")
    from_unit = str(arguments.get("from_unit", "")).lower()
    to_unit = str(arguments.get("to_unit", "")).lower()
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError("'value' must be a number")

    if from_unit in _LENGTH_TO_METRES and to_unit in _LENGTH_TO_METRES:
        result = value * _LENGTH_TO_METRES[from_unit] / _LENGTH_TO_METRES[to_unit]
        category = "length"
    elif from_unit in _MASS_TO_KG and to_unit in _MASS_TO_KG:
        result = value * _MASS_TO_KG[from_unit] / _MASS_TO_KG[to_unit]
        category = "mass"
    elif from_unit in _TEMPERATURE_UNITS and to_unit in _TEMPERATURE_UNITS:
        result = _from_celsius(_to_celsius(value, from_unit), to_unit)
        category = "temperature"
    else:
        supported = sorted(
            list(_LENGTH_TO_METRES) + list(_MASS_TO_KG) + list(_TEMPERATURE_UNITS)
        )
        raise ValueError(
            f"Cannot convert {from_unit!r} to {to_unit!r}. "
            f"Both units must be in the same category. Supported: {supported}"
        )
    return {
        "value": value,
        "from_unit": from_unit,
        "to_unit": to_unit,
        "category": category,
        "result": round(result, 6),
    }


# --------------------------------------------------------------------------
# 4. Date / time helper
# --------------------------------------------------------------------------


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"'{field}' must be a date string like '2026-12-25'")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"'{field}' must be a date string like '2026-12-25'")


def datetime_helper(arguments: dict) -> dict:
    """Current UTC time, add days to a date, or count days between dates."""
    action = arguments.get("action")
    if action == "now":
        now = datetime.now(timezone.utc)
        return {
            "action": "now",
            "utc_datetime": now.isoformat(timespec="seconds"),
            "utc_date": now.date().isoformat(),
            "weekday": now.strftime("%A"),
        }
    if action == "add_days":
        start = _parse_date(arguments.get("date"), "date")
        days = arguments.get("days")
        if not isinstance(days, int) or isinstance(days, bool):
            raise ValueError("'days' must be an integer")
        result = start + timedelta(days=days)
        return {
            "action": "add_days",
            "date": start.isoformat(),
            "days": days,
            "result_date": result.isoformat(),
            "weekday": result.strftime("%A"),
        }
    if action == "days_between":
        start = _parse_date(arguments.get("start_date"), "start_date")
        end = _parse_date(arguments.get("end_date"), "end_date")
        return {
            "action": "days_between",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "days": (end - start).days,
        }
    raise ValueError("'action' must be 'now', 'add_days' or 'days_between'")


# --------------------------------------------------------------------------
# 5. Extractive text summarizer
# --------------------------------------------------------------------------


def text_summarizer(arguments: dict) -> dict:
    """Pick the most important sentences from a text (extractive summary)."""
    text = arguments.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("'text' must be a non-empty string")
    max_sentences = arguments.get("max_sentences", 2)
    if not isinstance(max_sentences, int) or not 1 <= max_sentences <= 10:
        raise ValueError("'max_sentences' must be an integer between 1 and 10")

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    if len(sentences) <= max_sentences:
        return {
            "summary": " ".join(sentences),
            "sentences_used": len(sentences),
            "sentences_total": len(sentences),
        }

    frequencies = Counter(_tokens(text))
    scored = []
    for index, sentence in enumerate(sentences):
        words = _tokens(sentence)
        score = sum(frequencies[word] for word in words) / max(len(words), 1)
        scored.append((score, index, sentence))

    best = sorted(scored, reverse=True)[:max_sentences]
    # Restore original reading order for a natural summary.
    summary = " ".join(sentence for _, _, sentence in sorted(best, key=lambda x: x[1]))
    return {
        "summary": summary,
        "sentences_used": max_sentences,
        "sentences_total": len(sentences),
    }


# --------------------------------------------------------------------------
# Tool registry: name -> (function, MCP tool definition with inputSchema)
# --------------------------------------------------------------------------

TOOLS: dict[str, dict] = {
    "calculator": {
        "function": calculator,
        "definition": {
            "name": "calculator",
            "description": (
                "Safely evaluate a maths expression. Supports + - * / // % **, "
                "parentheses, sqrt/abs/round/min/max/sin/cos/tan/log/log10/exp/"
                "floor/ceil and the constants pi and e."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "Maths expression, e.g. '(12 + 8) * sqrt(9)'",
                    }
                },
                "required": ["expression"],
            },
        },
    },
    "document_search": {
        "function": document_search,
        "definition": {
            "name": "document_search",
            "description": (
                "Search the bundled sample company policy documents "
                "(remote work, leave, expenses, security) and return the "
                "best matching snippets with scores."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search words"},
                    "top_k": {
                        "type": "integer",
                        "description": "How many results to return (1-10)",
                        "default": 3,
                    },
                },
                "required": ["query"],
            },
        },
    },
    "unit_converter": {
        "function": unit_converter,
        "definition": {
            "name": "unit_converter",
            "description": (
                "Convert between units. Length: mm, cm, m, km, inch, ft, "
                "yard, mile. Mass: g, kg, tonne, lb, oz. Temperature: "
                "celsius, fahrenheit, kelvin."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "value": {"type": "number", "description": "Value to convert"},
                    "from_unit": {"type": "string", "description": "Unit of value"},
                    "to_unit": {"type": "string", "description": "Target unit"},
                },
                "required": ["value", "from_unit", "to_unit"],
            },
        },
    },
    "datetime_helper": {
        "function": datetime_helper,
        "definition": {
            "name": "datetime_helper",
            "description": (
                "Date and time help. action 'now' returns the current UTC "
                "date/time; 'add_days' adds days to a date; 'days_between' "
                "counts days between two dates (YYYY-MM-DD)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["now", "add_days", "days_between"],
                    },
                    "date": {"type": "string", "description": "For add_days"},
                    "days": {"type": "integer", "description": "For add_days"},
                    "start_date": {"type": "string", "description": "For days_between"},
                    "end_date": {"type": "string", "description": "For days_between"},
                },
                "required": ["action"],
            },
        },
    },
    "text_summarizer": {
        "function": text_summarizer,
        "definition": {
            "name": "text_summarizer",
            "description": (
                "Summarize a text by selecting its most important sentences "
                "(extractive summarization, no external model needed)."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to summarize"},
                    "max_sentences": {
                        "type": "integer",
                        "description": "Sentences in the summary (1-10)",
                        "default": 2,
                    },
                },
                "required": ["text"],
            },
        },
    },
}
