"""Tests for message conversation history model.

Author: Leif Naess
"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.message import Message, MessageRole


class TestMessageModel:
    """Tests for the Message ORM model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_create_message(self, session: AsyncSession) -> None:
        """Create a conversation message."""
        msg = Message(
            chat_id=12345,
            role=MessageRole.USER,
            content="Hello, AIOS!",
        )
        session.add(msg)
        await session.commit()

        fetched = await session.get(Message, msg.id)

        assert fetched is not None
        assert fetched.chat_id == 12345
        assert fetched.role == MessageRole.USER
        assert fetched.content == "Hello, AIOS!"
        assert fetched.agent_name == "chat"

    @pytest.mark.anyio
    async def test_query_by_chat_id(self, session: AsyncSession) -> None:
        """Messages can be queried by chat ID."""
        session.add_all(
            [
                Message(chat_id=100, role=MessageRole.USER, content="msg1"),
                Message(chat_id=100, role=MessageRole.ASSISTANT, content="reply1"),
                Message(chat_id=200, role=MessageRole.USER, content="msg2"),
            ]
        )
        await session.commit()

        stmt = select(Message).where(Message.chat_id == 100)
        result = await session.execute(stmt)
        messages = result.scalars().all()

        assert len(messages) == 2

    @pytest.mark.anyio
    async def test_message_roles(self, session: AsyncSession) -> None:
        """All message roles can be stored."""
        for role in MessageRole:
            session.add(Message(chat_id=1, role=role, content=f"test {role}"))
        await session.commit()

        stmt = select(Message).where(Message.chat_id == 1)
        result = await session.execute(stmt)
        messages = result.scalars().all()

        assert len(messages) == len(MessageRole)

    @pytest.mark.anyio
    async def test_repr(self, session: AsyncSession) -> None:
        """Message __repr__ includes key fields."""
        msg = Message(chat_id=42, role=MessageRole.USER, content="test")
        session.add(msg)
        await session.commit()

        assert "Message" in repr(msg)
        assert "42" in repr(msg)
