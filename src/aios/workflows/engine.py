"""Workflow execution engine.

Author: Leif Naess
"""

import logging
import time
from dataclasses import dataclass, field

from aios.workflows.base import BaseWorkflow, WorkflowContext

logger = logging.getLogger(__name__)


@dataclass
class WorkflowResult:
    """Outcome of a workflow execution.

    Author: Leif Naess
    """

    workflow_name: str
    success: bool
    context: WorkflowContext = field(default_factory=dict)
    error: str | None = None
    failed_node: str | None = None
    elapsed_seconds: float = 0.0


class WorkflowEngine:
    """Execute workflows as sequential node pipelines.

    Author: Leif Naess
    """

    async def run(
        self, workflow: BaseWorkflow, initial_context: WorkflowContext | None = None
    ) -> WorkflowResult:
        """Execute all nodes in a workflow sequentially.

        Author: Leif Naess
        """
        context = dict(initial_context) if initial_context else {}
        nodes = workflow.get_nodes()
        start = time.monotonic()

        logger.info(
            "Starting workflow=%s with %d nodes",
            workflow.workflow_name,
            len(nodes),
        )

        for node in nodes:
            logger.info("Executing node=%s in workflow=%s", node.name, workflow.workflow_name)
            try:
                context = await node.execute(context)
            except Exception as exc:
                elapsed = time.monotonic() - start
                logger.exception(
                    "Node=%s failed in workflow=%s: %s",
                    node.name,
                    workflow.workflow_name,
                    exc,
                )
                return WorkflowResult(
                    workflow_name=workflow.workflow_name,
                    success=False,
                    context=context,
                    error=str(exc),
                    failed_node=node.name,
                    elapsed_seconds=elapsed,
                )

        elapsed = time.monotonic() - start
        logger.info(
            "Workflow=%s completed successfully in %.2fs",
            workflow.workflow_name,
            elapsed,
        )
        return WorkflowResult(
            workflow_name=workflow.workflow_name,
            success=True,
            context=context,
            elapsed_seconds=elapsed,
        )
