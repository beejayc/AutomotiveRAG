"""Strict read-only Cypher validator for guarded Text-to-Cypher execution.

Ensures LLM-generated Cypher queries can NEVER mutate the Neo4j AuraDB
Knowledge Graph, invoke administrative/APOC procedures, chain multiple
statements, or return unbounded result sets.
"""

from __future__ import annotations

import re

class UnsafeCypherError(ValueError):
    """Raised when a Cypher query violates read-only or safety guardrails."""


# Forbidden write / admin / procedure tokens (checked case-insensitively outside strings)
_FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CREATE", re.compile(r"\bCREATE\b", re.IGNORECASE)),
    ("MERGE", re.compile(r"\bMERGE\b", re.IGNORECASE)),
    ("DELETE", re.compile(r"\bDELETE\b", re.IGNORECASE)),
    ("DETACH", re.compile(r"\bDETACH\b", re.IGNORECASE)),
    ("SET", re.compile(r"\bSET\b", re.IGNORECASE)),
    ("REMOVE", re.compile(r"\bREMOVE\b", re.IGNORECASE)),
    ("DROP", re.compile(r"\bDROP\b", re.IGNORECASE)),
    ("CALL", re.compile(r"\bCALL\b", re.IGNORECASE)),
    ("LOAD CSV", re.compile(r"\bLOAD\s+CSV\b", re.IGNORECASE)),
    ("FOREACH", re.compile(r"\bFOREACH\b", re.IGNORECASE)),
    ("APOC.", re.compile(r"\bAPOC\s*\.", re.IGNORECASE)),
    ("DBMS.", re.compile(r"\bDBMS\s*\.", re.IGNORECASE)),
)

_MATCH_RE = re.compile(r"\bMATCH\b", re.IGNORECASE)
_RETURN_RE = re.compile(r"\bRETURN\b", re.IGNORECASE)
_TRAILING_LIMIT_RE = re.compile(r"\bLIMIT\s+(\d+)\s*$", re.IGNORECASE)
_ANY_LIMIT_EXPR_RE = re.compile(r"\bLIMIT\s+([^\s]+)\s*$", re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"^\s*```(?:cypher)?\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL | re.IGNORECASE)


def _strip_comments_and_mask_strings(cypher: str) -> tuple[str, str]:
    """Strip ``//`` and ``/* ... */`` comments outside string literals.

    Returns ``(comment_free_cypher, masked_cypher)`` where ``masked_cypher``
    replaces string literal contents with ``''`` so keyword/semicolon checks
    never false-positive on filter text while still catching obfuscated tokens.
    """
    clean_chars: list[str] = []
    masked_chars: list[str] = []
    i = 0
    n = len(cypher)
    in_quote: str | None = None

    while i < n:
        ch = cypher[i]

        if in_quote is not None:
            clean_chars.append(ch)
            if ch == "\\" and i + 1 < n:
                clean_chars.append(cypher[i + 1])
                i += 2
                continue
            if ch == in_quote:
                # Handle Cypher escaped doubled quote inside string
                if i + 1 < n and cypher[i + 1] == in_quote:
                    clean_chars.append(cypher[i + 1])
                    i += 2
                    continue
                masked_chars.append(in_quote)
                in_quote = None
            i += 1
            continue

        # Start of single- or double-quoted string literal
        if ch in ("'", '"'):
            in_quote = ch
            clean_chars.append(ch)
            masked_chars.append(ch)
            i += 1
            continue

        # Single-line comment // ...
        if ch == "/" and i + 1 < n and cypher[i + 1] == "/":
            i += 2
            while i < n and cypher[i] != "\n":
                i += 1
            clean_chars.append(" ")
            masked_chars.append(" ")
            continue

        # Block comment /* ... */
        if ch == "/" and i + 1 < n and cypher[i + 1] == "*":
            end = cypher.find("*/", i + 2)
            if end == -1:
                raise UnsafeCypherError("Unterminated block comment in Cypher query.")
            i = end + 2
            clean_chars.append(" ")
            masked_chars.append(" ")
            continue

        clean_chars.append(ch)
        masked_chars.append(ch)
        i += 1

    if in_quote is not None:
        raise UnsafeCypherError("Unterminated string literal in Cypher query.")

    return "".join(clean_chars).strip(), "".join(masked_chars).strip()


def validate_readonly_cypher(cypher: str, *, max_limit: int = 25) -> str:
    """Validate and sanitize a read-only Cypher query, clamping ``LIMIT <= max_limit``.

    Raises :class:`UnsafeCypherError` on any write/admin clause, multi-statement
    semicolon, missing ``MATCH``/``RETURN``, or malformed syntax.
    """
    if not isinstance(cypher, str) or not cypher.strip():
        raise UnsafeCypherError("Cypher query must be a non-empty string.")
    if max_limit < 1:
        raise ValueError(f"max_limit must be >= 1, got {max_limit}")

    text = cypher.strip()
    fence_match = _CODE_FENCE_RE.match(text)
    if fence_match:
        text = fence_match.group(1).strip()

    cleaned, masked = _strip_comments_and_mask_strings(text)
    if not cleaned:
        raise UnsafeCypherError("Cypher query is empty after stripping comments.")

    # Reject multi-statement queries (any semicolon outside string literals)
    if ";" in masked:
        raise UnsafeCypherError("Semicolons / multi-statement Cypher queries are forbidden.")

    # Check forbidden write / admin / procedure clauses
    for label, pattern in _FORBIDDEN_PATTERNS:
        if pattern.search(masked):
            raise UnsafeCypherError(f"Forbidden Cypher clause detected: {label}")

    # Require MATCH and RETURN
    if not _MATCH_RE.search(masked):
        raise UnsafeCypherError("Read-only Cypher query must contain a MATCH clause.")
    if not _RETURN_RE.search(masked):
        raise UnsafeCypherError("Read-only Cypher query must contain a RETURN clause.")

    # Enforce or clamp LIMIT <= max_limit
    int_limit_match = _TRAILING_LIMIT_RE.search(cleaned)
    if int_limit_match:
        requested = int(int_limit_match.group(1))
        clamped = min(max(1, requested), max_limit)
        cleaned = _TRAILING_LIMIT_RE.sub(f"LIMIT {clamped}", cleaned)
    elif _ANY_LIMIT_EXPR_RE.search(cleaned):
        # Replace non-literal LIMIT expressions (e.g. $limit) with explicit clamped integer
        cleaned = _ANY_LIMIT_EXPR_RE.sub(f"LIMIT {max_limit}", cleaned)
    else:
        cleaned = f"{cleaned} LIMIT {max_limit}"

    return cleaned
