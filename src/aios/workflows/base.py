"""Base classes for workflow nodes and workflows.

Author: Leif Naess
"""

import logging
from abc import ABC, abstractmethod
from typing import Any

logger = logging.getLogger(__name__)

WorkflowContext = dict[str, Any]


class BaseNode(ABC):
    """Abstract base class for a single step in a workflow pipeline.

    Nodes receive a mutable context dict, perform their work, and return the
    updated context.

    Author: Leif Naess
    """

    @property
    def name(self) -> str:
        """Return the node's class name as its identifier.

        Author: Leif Naess
        """
        return self.__class__.__name__

    @abstractmethod
    async def execute(self, context: WorkflowContext) -> WorkflowContext:
        """Execute this node's logic and return the updated context.

        Author: Leif Naess
        """


class BaseWorkflow(ABC):
    """Abstract base class for a workflow — an ordered sequence of nodes.

    Author: Leif Naess
    """

    @property
    @abstractmethod
    def workflow_name(self) -> str:
        """Return the workflow's unique name.

        Author: Leif Naess
        """

    @abstractmethod
    def get_nodes(self) -> list[BaseNode]:
        """Return the ordered list of nodes for this workflow.

        Author: Leif Naess
        """
