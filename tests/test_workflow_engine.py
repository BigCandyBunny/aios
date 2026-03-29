"""Tests for the workflow engine.

Author: Leif Naess
"""

import pytest

from aios.workflows.base import BaseNode, BaseWorkflow, WorkflowContext
from aios.workflows.engine import WorkflowEngine


class AddValueNode(BaseNode):
    """Test node that adds a value to the context.

    Author: Leif Naess
    """

    def __init__(self, key: str, value: object) -> None:
        self._key = key
        self._value = value

    async def execute(self, context: WorkflowContext) -> WorkflowContext:
        """Add a key-value pair to context.

        Author: Leif Naess
        """
        context[self._key] = self._value
        return context


class MultiplyNode(BaseNode):
    """Test node that multiplies a numeric context value.

    Author: Leif Naess
    """

    def __init__(self, key: str, factor: int) -> None:
        self._key = key
        self._factor = factor

    async def execute(self, context: WorkflowContext) -> WorkflowContext:
        """Multiply a context value by a factor.

        Author: Leif Naess
        """
        context[self._key] = context[self._key] * self._factor
        return context


class FailingNode(BaseNode):
    """Test node that always raises an exception.

    Author: Leif Naess
    """

    async def execute(self, context: WorkflowContext) -> WorkflowContext:
        """Raise a RuntimeError.

        Author: Leif Naess
        """
        raise RuntimeError("intentional failure")


class SimpleWorkflow(BaseWorkflow):
    """Test workflow with configurable nodes.

    Author: Leif Naess
    """

    def __init__(self, name: str, nodes: list[BaseNode]) -> None:
        self._name = name
        self._nodes = nodes

    @property
    def workflow_name(self) -> str:
        """Return workflow name.

        Author: Leif Naess
        """
        return self._name

    def get_nodes(self) -> list[BaseNode]:
        """Return configured nodes.

        Author: Leif Naess
        """
        return self._nodes


class TestWorkflowEngine:
    """Tests for WorkflowEngine execution.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_empty_workflow(self) -> None:
        """Workflow with no nodes succeeds with empty context."""
        engine = WorkflowEngine()
        workflow = SimpleWorkflow("empty", [])

        result = await engine.run(workflow)

        assert result.success is True
        assert result.workflow_name == "empty"
        assert result.context == {}
        assert result.error is None

    @pytest.mark.anyio
    async def test_single_node(self) -> None:
        """Single-node workflow adds value to context."""
        engine = WorkflowEngine()
        workflow = SimpleWorkflow("single", [AddValueNode("key", "value")])

        result = await engine.run(workflow)

        assert result.success is True
        assert result.context["key"] == "value"

    @pytest.mark.anyio
    async def test_two_node_pipeline(self) -> None:
        """Two-node pipeline passes context through sequentially."""
        engine = WorkflowEngine()
        workflow = SimpleWorkflow(
            "pipeline",
            [AddValueNode("count", 5), MultiplyNode("count", 3)],
        )

        result = await engine.run(workflow)

        assert result.success is True
        assert result.context["count"] == 15

    @pytest.mark.anyio
    async def test_initial_context_preserved(self) -> None:
        """Initial context values are available to nodes."""
        engine = WorkflowEngine()
        workflow = SimpleWorkflow("with-init", [MultiplyNode("x", 2)])

        result = await engine.run(workflow, initial_context={"x": 10})

        assert result.success is True
        assert result.context["x"] == 20

    @pytest.mark.anyio
    async def test_failing_node_returns_failure(self) -> None:
        """Workflow stops and returns failure when a node raises."""
        engine = WorkflowEngine()
        workflow = SimpleWorkflow(
            "with-failure",
            [AddValueNode("a", 1), FailingNode(), AddValueNode("b", 2)],
        )

        result = await engine.run(workflow)

        assert result.success is False
        assert result.failed_node == "FailingNode"
        assert "intentional failure" in (result.error or "")
        assert "a" in result.context
        assert "b" not in result.context

    @pytest.mark.anyio
    async def test_elapsed_time_tracked(self) -> None:
        """Workflow result includes elapsed time."""
        engine = WorkflowEngine()
        workflow = SimpleWorkflow("timed", [AddValueNode("x", 1)])

        result = await engine.run(workflow)

        assert result.elapsed_seconds >= 0.0

    @pytest.mark.anyio
    async def test_initial_context_not_mutated(self) -> None:
        """Original initial_context dict is not mutated."""
        engine = WorkflowEngine()
        workflow = SimpleWorkflow("no-mutate", [AddValueNode("new_key", "val")])
        original = {"existing": "data"}

        await engine.run(workflow, initial_context=original)

        assert "new_key" not in original
