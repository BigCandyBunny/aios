"""Tests for aios.models.result.

Author: Leif Naess
"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.event import Event
from aios.models.result import Result, ResultStatus


class TestResultModel:
    """Tests for the Result ORM model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_create_result_linked_to_event(self, session: AsyncSession) -> None:
        """Result is created and linked to its parent event."""
        event = Event(source="gmail", event_type="new_email")
        session.add(event)
        await session.commit()

        result = Result(
            event_id=event.id,
            workflow_name="gmail_summary",
            output='{"summary": "test"}',
        )
        session.add(result)
        await session.commit()

        fetched = await session.get(Result, result.id)

        assert fetched is not None
        assert fetched.event_id == event.id
        assert fetched.workflow_name == "gmail_summary"
        assert fetched.status == ResultStatus.SUCCESS

    @pytest.mark.anyio
    async def test_result_failure_with_error_message(self, session: AsyncSession) -> None:
        """Failed result stores error message."""
        event = Event(source="webhook", event_type="test")
        session.add(event)
        await session.commit()

        result = Result(
            event_id=event.id,
            workflow_name="test_workflow",
            status=ResultStatus.FAILURE,
            error_message="Connection timeout",
        )
        session.add(result)
        await session.commit()

        fetched = await session.get(Result, result.id)

        assert fetched is not None
        assert fetched.status == ResultStatus.FAILURE
        assert fetched.error_message == "Connection timeout"

    @pytest.mark.anyio
    async def test_query_results_by_event(self, session: AsyncSession) -> None:
        """Results can be queried by event_id."""
        event = Event(source="test", event_type="multi")
        session.add(event)
        await session.commit()

        session.add_all(
            [
                Result(event_id=event.id, workflow_name="wf1"),
                Result(event_id=event.id, workflow_name="wf2"),
            ]
        )
        await session.commit()

        stmt = select(Result).where(Result.event_id == event.id)
        rows = (await session.execute(stmt)).scalars().all()

        assert len(rows) == 2

    @pytest.mark.anyio
    async def test_result_repr(self, session: AsyncSession) -> None:
        """Result __repr__ includes key fields."""
        event = Event(source="test", event_type="repr")
        session.add(event)
        await session.commit()

        result = Result(event_id=event.id, workflow_name="test_wf")
        session.add(result)
        await session.commit()

        repr_str = repr(result)

        assert "Result" in repr_str
        assert "test_wf" in repr_str
