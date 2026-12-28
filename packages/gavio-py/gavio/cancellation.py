"""Cooperative cancellation for provider requests."""

from __future__ import annotations

import asyncio
from threading import Event


class CancellationToken:
    """Thread-safe cancellation signal accepted by provider requests.

    With the stdlib ``urllib`` transport, cancellation returns control to the
    caller promptly. The blocking worker thread may continue until its response
    arrives or its configured HTTP timeout expires.
    """

    def __init__(self) -> None:
        self._event = Event()

    def cancel(self) -> None:
        """Request cancellation. Repeated calls are harmless."""
        self._event.set()

    @property
    def cancelled(self) -> bool:
        """Whether cancellation has been requested."""
        return self._event.is_set()

    async def wait(self) -> None:
        """Wait asynchronously until cancellation is requested."""
        while not self.cancelled:
            await asyncio.sleep(0.01)
