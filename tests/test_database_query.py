"""Tests for database query tool.

Author: Leif Naess
"""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from aios.agents.tools.database_query import (
    DatabaseQueryError,
    database_query,
    validate_query,
)
from aios.models.event import Event


class TestValidateQuery:
    """Tests for SQL query validation.

    Author: Leif Naess
    """

    def test_select_allowed(self) -> None:
        """SELECT queries pass validation."""
        validate_query("SELECT * FROM events")

    def test_insert_rejected(self) -> None:
        """INSERT queries are rejected."""
        with pytest.raises(DatabaseQueryError, match="Only SELECT"):
            validate_query("INSERT INTO events VALUES (1)")

    def test_update_rejected(self) -> None:
        """UPDATE queries are rejected."""
        with pytest.raises(DatabaseQueryError, match="Only SELECT"):
            validate_query("UPDATE events SET source = 'x'")

    def test_delete_rejected(self) -> None:
        """DELETE queries are rejected."""
        with pytest.raises(DatabaseQueryError, match="Only SELECT"):
            validate_query("DELETE FROM events")

    def test_drop_rejected(self) -> None:
        """DROP queries are rejected."""
        with pytest.raises(DatabaseQueryError, match="Only SELECT"):
            validate_query("DROP TABLE events")

    def test_non_select_rejected(self) -> None:
        """Non-SELECT statements are rejected."""
        with pytest.raises(DatabaseQueryError, match="Only SELECT"):
            validate_query("EXPLAIN SELECT 1")

    def test_multiple_statements_rejected(self) -> None:
        """Multiple statements separated by semicolons are rejected."""
        with pytest.raises(DatabaseQueryError, match="Multiple statements"):
            validate_query("SELECT 1; DROP TABLE events")

    def test_case_insensitive_detection(self) -> None:
        """Forbidden keywords detected case-insensitively."""
        with pytest.raises(DatabaseQueryError, match="Forbidden keyword"):
            validate_query("SELECT 1 UNION ALL insert INTO events VALUES (1)")


class TestDatabaseQuery:
    """Tests for executing read-only queries.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_query_returns_results(self, session: AsyncSession) -> None:
        """Valid SELECT query returns formatted results."""
        session.add(Event(source="test", event_type="query_test"))
        await session.commit()

        result = await database_query(session, "SELECT source, event_type FROM events")

        assert "test" in result
        assert "query_test" in result

    @pytest.mark.anyio
    async def test_empty_result(self, session: AsyncSession) -> None:
        """Query with no matching rows returns message."""
        result = await database_query(session, "SELECT * FROM events WHERE source = 'nonexistent'")

        assert "no results" in result.lower()

    @pytest.mark.anyio
    async def test_dangerous_query_rejected(self, session: AsyncSession) -> None:
        """Dangerous queries are rejected before execution."""
        with pytest.raises(DatabaseQueryError):
            await database_query(session, "DROP TABLE events")
