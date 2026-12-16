"""Optional entry point for ECLYPSE Studio."""

from importlib import import_module

from eclypse.simulation.config import _require_module

_require_module("eclypse_studio", install_target='"eclypse[studio]"')
Studio = import_module("eclypse_studio").Studio

__all__ = ["Studio"]
