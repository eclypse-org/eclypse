"""Optional entry point for ECLYPSE Studio."""

try:
    from eclypse_studio import Studio  # type: ignore[import-not-found]
except ModuleNotFoundError as exc:
    if exc.name != "eclypse_studio":
        raise
    raise ImportError(
        'Install Studio with pip install "eclypse[studio]" or install its local wheel.'
    ) from exc

__all__ = ["Studio"]
