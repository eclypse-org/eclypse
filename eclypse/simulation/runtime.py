"""Runtime environment helpers for simulations."""

from __future__ import annotations

import os
from typing import (
    TYPE_CHECKING,
)

from eclypse.utils._logging import config_logger
from eclypse.utils.constants import (
    LOG_FILE,
    LOG_LEVEL,
    RND_SEED,
)
from eclypse.utils.defaults import (
    DEFAULT_RAY_RUNTIME_ENV_VARS,
    SIMULATION_LOG_FILENAME,
)

if TYPE_CHECKING:
    from pathlib import Path


def build_runtime_env(
    seed: int,
    log_level: str,
    path: Path,
    log_to_file: bool,
) -> dict[str, str]:
    """Build the environment variables required by a simulation runtime."""
    env_vars = {
        **DEFAULT_RAY_RUNTIME_ENV_VARS,
        RND_SEED: str(seed),
        LOG_LEVEL: log_level,
    }
    if log_to_file:
        env_vars[LOG_FILE] = str(path / SIMULATION_LOG_FILENAME)
    if os.getenv("ECLYPSE_CLI_STDERR") == "1":
        env_vars["ECLYPSE_CLI_STDERR"] = "1"
    return env_vars


def apply_runtime_env(env_vars: dict[str, str]):
    """Apply runtime environment variables and refresh logging configuration.

    The simulation's own variables replace those left by a previous simulation,
    while the default Ray variables can still be overridden from outside.
    """
    for key, value in env_vars.items():
        if key in DEFAULT_RAY_RUNTIME_ENV_VARS:
            os.environ.setdefault(key, value)
        else:
            os.environ[key] = value
    if LOG_FILE not in env_vars:
        os.environ.pop(LOG_FILE, None)
    config_logger()
