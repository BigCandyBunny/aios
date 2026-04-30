"""Declarative base for all ORM models.

Lives in its own leaf module so cross-package model files (e.g. the
homelab inspector under ``aios.homelab.models``) can import ``Base``
without triggering the model-registration imports in ``aios.models.__init__``,
which would otherwise create a circular import.

Author: Leif Naess
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all ORM models.

    Author: Leif Naess
    """
