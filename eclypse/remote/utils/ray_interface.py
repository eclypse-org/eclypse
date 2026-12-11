"""Module for RayInterface class.

It provides a simple interface to customise and configure the Ray backend used by
Eclypse.
"""

from __future__ import annotations

import os
from contextlib import redirect_stderr
from importlib import import_module
from typing import (
    TYPE_CHECKING,
    Any,
)

from eclypse.utils.defaults import DEFAULT_RAY_RUNTIME_ENV_VARS

if TYPE_CHECKING:
    from ray import ObjectRef
    from ray.actor import ActorHandle


class RayInterface:
    """A simple interface to customise and configure the Ray backend used by Eclypse."""

    def __init__(self):
        """Initialize the RayInterface."""
        self._backend = None
        os.environ.update(DEFAULT_RAY_RUNTIME_ENV_VARS)

    def init(self, runtime_env: dict[str, Any], *, address: str | None = None):
        """Initialize the Ray backend with the given runtime environment.

        Args:
            runtime_env (dict[str, Any]): The runtime environment to use for Ray.
            address: Explicit Ray address, `local`, or `auto`.
        """
        options = {"address": address} if address is not None else {}
        self.backend.init(runtime_env=runtime_env, **options)

    def get(self, obj: ObjectRef) -> Any:
        """Get the result of a Ray task or a list of Ray tasks.

        Ignores any output to stderr.

        Args:
            obj (ObjectRef): The Ray task or list of Ray tasks.

        Returns:
            Any | list[Any]: The result of the Ray task or list of Ray tasks.
        """
        with (
            open(os.devnull, "w", encoding="utf-8") as devnull,
            redirect_stderr(devnull),
        ):
            return self.backend.get(obj)

    def put(self, obj: Any) -> ObjectRef:
        """Put an object into the Ray object store.

        Args:
            obj (Any): The object to put into the Ray object store.

        Returns:
            ObjectRef: A reference to the object in the Ray object store.
        """
        return self.backend.put(obj)

    def get_size(self, refs: list[ObjectRef]) -> int:
        """Get the total size of objects stored in the Ray object store.

        The size is the one of the serialized objects, i.e., what is actually
        transferred between Ray actors.

        Args:
            refs (list[ObjectRef]): The references to the objects.

        Returns:
            int: The total size of the objects in bytes.
        """
        locations = self.backend.experimental.get_object_locations(refs)
        return sum(location["object_size"] for location in locations.values())

    def get_actor(self, name: str) -> ActorHandle:
        """Get a Ray actor by its name.

        Args:
            name (str): The name of the Ray actor.

        Returns:
            ActorHandle: The Ray actor handle.
        """
        return self.backend.get_actor(name)

    def remote(self, fn_or_class):
        """Handle the remote execution of a function or class.

        Args:
            fn_or_class: The function or class to execute remotely.

        Returns:
            ObjectRef: A reference to the remote execution result.
        """
        return self.backend.remote(fn_or_class)

    @property
    def backend(self):
        """Get the Ray backend.

        If the backend is not initialised, it will attempt to import
        Ray and set it as the backend.

        Returns:
            Any: The Ray backend.

        Raises:
            ImportError: If Ray cannot be imported, indicating that
                the required dependencies are missing.
        """
        if self._backend is None:
            self._backend = import_module("ray")
        return self._backend


ray_backend = RayInterface()
