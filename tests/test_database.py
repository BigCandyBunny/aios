"""Tests for aios.database and aios.models.event.

Author: Leif Naess
"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.event import Event, EventStatus


class TestEventModel:
    """Tests for the Event ORM model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_create_event(self, session: AsyncSession) -> None:
        """Create an event and verify it persists."""
        event = Event(source="gmail", event_type="new_email", payload='{"id": "123"}')
        session.add(event)
        await session.commit()

        result = await session.get(Event, event.id)

        assert result is not None
        assert result.source == "gmail"
        assert result.event_type == "new_email"
        assert result.payload == '{"id": "123"}'

    @pytest.mark.anyio
    async def test_event_default_status(self, session: AsyncSession) -> None:
        """New events default to PENDING status."""
        event = Event(source="webhook", event_type="test")
        session.add(event)
        await session.commit()

        result = await session.get(Event, event.id)

        assert result is not None
        assert result.status == EventStatus.PENDING

    @pytest.mark.anyio
    async def test_event_status_transition(self, session: AsyncSession) -> None:
        """Event status can be updated through its lifecycle."""
        event = Event(source="telegram", event_type="message")
        session.add(event)
        await session.commit()

        event.status = EventStatus.PROCESSING
        await session.commit()
        await session.refresh(event)
        assert event.status == EventStatus.PROCESSING

        event.status = EventStatus.COMPLETED
        await session.commit()
        await session.refresh(event)
        assert event.status == EventStatus.COMPLETED

    @pytest.mark.anyio
    async def test_query_events_by_source(self, session: AsyncSession) -> None:
        """Events can be queried by source."""
        session.add_all(
            [
                Event(source="gmail", event_type="new_email"),
                Event(source="gmail", event_type="new_email"),
                Event(source="telegram", event_type="message"),
            ]
        )
        await session.commit()

        stmt = select(Event).where(Event.source == "gmail")
        result = await session.execute(stmt)
        events = result.scalars().all()

        assert len(events) == 2

    @pytest.mark.anyio
    async def test_query_events_by_status(self, session: AsyncSession) -> None:
        """Events can be filtered by status."""
        e1 = Event(source="test", event_type="a")
        e2 = Event(source="test", event_type="b", status=EventStatus.COMPLETED)
        session.add_all([e1, e2])
        await session.commit()

        stmt = select(Event).where(Event.status == EventStatus.PENDING)
        result = await session.execute(stmt)
        pending = result.scalars().all()

        assert len(pending) == 1
        assert pending[0].event_type == "a"

    @pytest.mark.anyio
    async def test_event_repr(self, session: AsyncSession) -> None:
        """Event __repr__ includes key fields."""
        event = Event(source="gmail", event_type="test")
        session.add(event)
        await session.commit()

        repr_str = repr(event)

        assert "Event" in repr_str
        assert "gmail" in repr_str
