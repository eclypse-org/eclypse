"""Module for the EclypseMPI class.

It implements the MPI communication protocol among services in the same application.
"""

from __future__ import annotations

import inspect
from datetime import datetime
from functools import wraps
from typing import (
    TYPE_CHECKING,
    Any,
)

from eclypse.remote.communication.interface import (
    EclypseCommunicationInterface,
)
from eclypse.remote.utils import ResponseCode

from ._message_queue import MessageQueue
from .requests import (
    BroadcastRequest,
    MulticastRequest,
    UnicastRequest,
)
from .response import Response

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from eclypse.remote.communication import Route
    from eclypse.remote.service import Service

    from .message import Message


class EclypseMPI(EclypseCommunicationInterface):
    """EclypseMPI class.

    It implements the MPI communication protocol among services in the same application,
    deployed within the same infrastructure.

    It allows to send and receive messages among services, and to broadcast messages as
    well. The protocol is implemented by using the `MPIRequest` objects, which employ
    asynchrony to handle the simulation of communication costs of interactions.
    """

    def __init__(self, service: Service):
        """Initializes the MPI interface.

        Args:
            service (Service): The service that uses the MPI interface.
        """
        super().__init__(service)
        self._input_queue = MessageQueue()

    def send(
        self,
        recipient_ids: str | list[str],
        data: dict[str, Any],
        timestamp: datetime | None = None,
    ) -> UnicastRequest | MulticastRequest:
        """Sends a message to a single recipient or multiple recipients.

        When awaited, the total wait time is the communication cost
        between the sender and the recipient in the case of a unicast,
        and the maximum communication cost among the interactions with
        the recipients in the case of a multicast. The result of this
        method **must be awaited**.

        Args:
            recipient_ids (str | list[str] | None):
                The ids of the recipients. If a single id is specified,
                the message is sent to a single recipient. If a list of
                ids is specified, the message is sent to multiple
                recipients.
            data (dict[str, Any]): The data to be sent. It must be a pickleable object.
            timestamp (datetime.datetime | None, optional): The timestamp of the \
                message. Defaults to datetime.datetime.now().

        Returns:
            UnicastRequest | MulticastRequest: The MPI request.

        Expected delivery failures are returned as Response codes. Check each
        response before waiting for an application reply. Other errors propagate.
        """
        if not timestamp:
            timestamp = datetime.now()

        if not isinstance(data, dict):
            raise ValueError("data must be a dictionary")

        if isinstance(recipient_ids, str):
            return UnicastRequest(
                recipient_ids, data=data, _mpi=self, timestamp=timestamp
            )
        if isinstance(recipient_ids, list):
            return MulticastRequest(
                recipient_ids, data=data, _mpi=self, timestamp=timestamp
            )

        raise ValueError("recipient_ids must be a string or a list of strings")

    def bcast(
        self,
        data: Any,
        timestamp: datetime | None = None,
    ) -> BroadcastRequest:
        """Broadcasts a message to all neighbor services.

        When awaited, the total wait time is the maximum communication cost
        among the interactions with neighbours. The result of this
        method **must be awaited**.

        Args:
            data (Any): The data to be sent. It must be a pickleable object.
            timestamp (datetime.datetime | None, optional): The timestamp of the \
                message. Defaults to datetime.datetime.now().

        Returns:
            BroadcastRequest: The Broadcast MPI request.
        """
        if not isinstance(data, dict):
            raise ValueError("data must be a dictionary")

        return BroadcastRequest(data=data, _mpi=self, timestamp=timestamp)

    def recv(
        self,
        timeout: float | None = None,
        *,
        source: str | None = None,
        block: bool = True,
    ) -> Coroutine[Any, Any, Message]:
        """Receive a message in the input queue.

        The result of this method **must be awaited**.

        Args:
            timeout (float | None, optional): The maximum time to wait for a message,
                in seconds. If None, waits until a message arrives. Defaults to None.
            source: Receive only from this sender, leaving other messages queued.
                If None, receive the oldest message globally.
            block: Wait for a matching message. If False, raise queue.Empty
                immediately when unavailable and ignore timeout. Defaults to True.

        Returns:
            Coroutine[Any, Any, Message]: The message in the input queue.

        Raises:
            queue.Empty: If block=False and no matching message is available.
            TimeoutError: If no message arrives within the timeout. The message
                arriving later stays in the queue for the next call.
        """
        return self._input_queue.pop(source, block, timeout)

    async def _not_connected_response(self) -> Any:
        return Response(
            ResponseCode.NOT_CONNECTED,
            message=f"Recipient '{self.service.id}' is not connected.",
        )

    def _route_not_found_response(self, recipient_id: str) -> Response:
        return Response(
            ResponseCode.ROUTE_NOT_FOUND,
            message=f"No usable route to recipient '{recipient_id}'.",
        )

    def _recipient_unavailable_response(
        self, recipient_id: str, error: Exception
    ) -> Response:
        lines = str(error).splitlines()
        detail = f": {lines[0]}" if lines else ""
        return Response(
            ResponseCode.RECIPIENT_UNAVAILABLE,
            message=(
                f"Recipient '{recipient_id}' is unavailable: "
                f"{type(error).__name__}{detail}"
            ),
        )

    async def _execute_request(  # pylint: disable=arguments-differ
        self, route: Route, **data
    ) -> Response:
        self._input_queue.put(route.sender_id, data)
        return Response()


def exchange(
    *,
    receive: bool = False,
    send: bool = False,
    broadcast: bool = False,
):
    """Decorator to require and send a message in a Service method.

    The decorated function must receive, send, or broadcast a message.
    Sending and broadcasting are mutually exclusive.

    Args:
        receive (bool, optional): True if the decorated function receives a message. \
            Defaults to False.
        send (bool, optional): True if the decorated function sends a message. \
            Defaults to False.
        broadcast (bool, optional): True if the decorated function
            broadcasts a message. Defaults to False.
    """
    if send and broadcast:
        raise ValueError(
            "The decorated function cannot send and broadcast at the same time"
        )

    if not send and not broadcast and not receive:
        raise ValueError(
            "The decorated function must send, broadcast, or receive a message"
        )

    def decorator(func):
        @wraps(func)
        async def wrapper(self: Service, *args, **kwargs):
            if receive:
                message = await self.mpi.recv()
                args = (message.source, message.data, *args)

            if inspect.iscoroutinefunction(func):
                next_args = await func(self, *args, **kwargs)
            else:
                next_args = func(self, *args, **kwargs)

            if send:
                return await self.mpi.send(*next_args)
            if broadcast:
                return await self.mpi.bcast(next_args)
            return next_args

        return wrapper

    return decorator
