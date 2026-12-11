"""Errors with machine-readable command context."""

from __future__ import annotations

from typing import Any


class CommandError(RuntimeError):
    """An error with optional classification and details for the CLI."""

    def __init__(
        self, message: str, *, details: dict[str, Any], code: str | None = None
    ):
        """Store the human message and structured context."""
        super().__init__(message)
        self.details = details
        self.code = code
