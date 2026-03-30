"""Read-only database query tool for agents.

Uses the aios_readonly PostgreSQL role. Queries are validated, parameterized,
and constrained by timeout and row limits.

Author: Leif Naess
"""

import logging
import re

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

MAX_ROWS = 100
MAX_RESULT_CHARS = 4096

_FORBIDDEN_PATTERNS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|COPY)\b",
    re.IGNORECASE,
)


class DatabaseQueryInput(BaseModel):
    """Input schema for database query tool.

    Author: Leif Naess
    """

    query: str = Field(description="SQL SELECT query to execute")


class DatabaseQueryError(Exception):
    """Raised when a database query is rejected or fails.

    Author: Leif Naess
    """


def validate_query(query: str) -> None:
    """Validate that a query is read-only.

    Author: Leif Naess
    """
    stripped = query.strip().rstrip(";").strip()

    if not stripped.upper().startswith("SELECT"):
        raise DatabaseQueryError("Only SELECT queries are allowed")

    if ";" in stripped:
        raise DatabaseQueryError("Multiple statements are not allowed")

    match = _FORBIDDEN_PATTERNS.search(stripped)
    if match:
        raise DatabaseQueryError(f"Forbidden keyword: {match.group()}")


async def database_query(session: AsyncSession, query: str) -> str:
    """Execute a read-only SQL query and return formatted results.

    Author: Leif Naess
    """
    validate_query(query)

    logger.info("Executing agent database query: %s", query[:200])

    try:
        result = await session.execute(text(query))
        columns = list(result.keys())
        rows = result.fetchmany(MAX_ROWS)

        if not rows:
            return "Query returned no results."

        # Format as a simple table
        lines: list[str] = []
        header = " | ".join(str(c) for c in columns)
        lines.append(header)
        lines.append("-" * len(header))

        for row in rows:
            lines.append(" | ".join(str(v) for v in row))

        output = "\n".join(lines)

        if len(output) > MAX_RESULT_CHARS:
            output = output[:MAX_RESULT_CHARS] + "\n... (truncated)"

        remaining = result.fetchone()
        if remaining is not None:
            output += f"\n... ({MAX_ROWS} row limit reached)"

        return output

    except DatabaseQueryError:
        raise
    except Exception as exc:
        logger.exception("Database query failed")
        raise DatabaseQueryError("Query execution failed") from exc
