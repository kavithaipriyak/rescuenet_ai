"""
events/event_bus.py
===================
Async in-process publish/subscribe event bus for RescueNet AI.

Design
------
- Subscribers register a handler coroutine per event type.
- ``publish()`` fans out the event to all matching handlers concurrently
  using ``asyncio.gather``.
- Handlers that raise are caught, logged, and do NOT abort other handlers.
- The bus is application-scoped (stored on ``app.state``) so all components
  share one instance.
- A subscriber can register for ``BaseEvent`` to receive every event type.

Usage::

    bus = EventBus()

    @bus.subscribe(FoodAnalyzed)
    async def on_food_analyzed(event: FoodAnalyzed) -> None:
        print(f"Food type: {event.food_type}")

    await bus.publish(FoodAnalyzed(donation_id="d1", food_type="Fruit - Apple", ...))
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any, Callable, Coroutine, Dict, List, Type, TypeVar

from backend.events.events import BaseEvent

logger = logging.getLogger("rescuenet.events.event_bus")

# Handler type: an async callable accepting any BaseEvent subclass
Handler = Callable[[Any], Coroutine[Any, Any, None]]

ET = TypeVar("ET", bound=BaseEvent)


class EventBus:
    """
    Lightweight async publish/subscribe event bus.

    Attributes:
        _handlers: Mapping from event class to list of registered handlers.
    """

    def __init__(self) -> None:
        self._handlers: Dict[Type[BaseEvent], List[Handler]] = defaultdict(list)
        self._publish_count: int = 0
        self._error_count: int = 0
        logger.debug("EventBus initialised")

    # ------------------------------------------------------------------
    # Subscription
    # ------------------------------------------------------------------

    def subscribe(
        self, event_type: Type[ET]
    ) -> Callable[[Handler], Handler]:
        """
        Decorator that registers an async handler for a specific event type.

        Args:
            event_type: The event class to subscribe to.  Use ``BaseEvent``
                        to receive every event.

        Returns:
            Decorator that registers the function and returns it unchanged.

        Example::

            @bus.subscribe(FoodAnalyzed)
            async def handler(event: FoodAnalyzed) -> None: ...
        """

        def decorator(fn: Handler) -> Handler:
            self._handlers[event_type].append(fn)
            logger.debug(
                "Subscribed %s to %s",
                fn.__qualname__,
                event_type.__name__,
            )
            return fn

        return decorator

    def subscribe_handler(self, event_type: Type[ET], handler: Handler) -> None:
        """
        Programmatically register a handler (non-decorator form).

        Args:
            event_type: The event class to subscribe to.
            handler:    Async callable that accepts the event.
        """
        self._handlers[event_type].append(handler)
        logger.debug(
            "Subscribed %s to %s (programmatic)",
            handler.__qualname__,
            event_type.__name__,
        )

    def unsubscribe(self, event_type: Type[ET], handler: Handler) -> bool:
        """
        Remove a previously registered handler.

        Args:
            event_type: The event class.
            handler:    The handler to remove.

        Returns:
            True if the handler was found and removed, False otherwise.
        """
        handlers = self._handlers.get(event_type, [])
        try:
            handlers.remove(handler)
            logger.debug(
                "Unsubscribed %s from %s",
                handler.__qualname__,
                event_type.__name__,
            )
            return True
        except ValueError:
            return False

    # ------------------------------------------------------------------
    # Publishing
    # ------------------------------------------------------------------

    async def publish(self, event: BaseEvent) -> int:
        """
        Fan out *event* to all matching handlers concurrently.

        Handlers are matched in two ways:
          1. Exact type match on the event class.
          2. ``BaseEvent`` catch-all subscribers.

        Each handler is called via ``asyncio.gather`` so all run
        concurrently.  If a handler raises, the error is logged and
        execution continues for remaining handlers.

        Args:
            event: The domain event to publish.

        Returns:
            Number of handlers that were invoked.
        """
        self._publish_count += 1

        # Collect exact-type handlers + BaseEvent catch-alls
        matched: List[Handler] = list(self._handlers.get(type(event), []))
        if type(event) is not BaseEvent:
            matched.extend(self._handlers.get(BaseEvent, []))

        if not matched:
            logger.debug(
                "No subscribers for %s | donation_id=%s",
                event.event_type,
                event.donation_id,
            )
            return 0

        logger.debug(
            "Publishing %s | donation_id=%s handlers=%d",
            event.event_type,
            event.donation_id,
            len(matched),
        )

        results = await asyncio.gather(
            *(self._safe_call(h, event) for h in matched),
            return_exceptions=False,
        )

        return len(matched)

    async def _safe_call(self, handler: Handler, event: BaseEvent) -> None:
        """
        Invoke a handler, swallowing and logging any exception.

        Args:
            handler: The async handler coroutine.
            event:   The event being published.
        """
        try:
            await handler(event)
        except Exception as exc:  # noqa: BLE001
            self._error_count += 1
            logger.error(
                "Handler %s raised on %s | donation_id=%s | error=%s",
                handler.__qualname__,
                event.event_type,
                event.donation_id,
                exc,
                exc_info=True,
            )

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    @property
    def stats(self) -> Dict[str, Any]:
        """Return runtime statistics for the event bus."""
        return {
            "publish_count": self._publish_count,
            "error_count": self._error_count,
            "subscribed_types": {
                k.__name__: len(v) for k, v in self._handlers.items() if v
            },
        }

    def clear(self) -> None:
        """Remove all registered handlers (useful in tests)."""
        self._handlers.clear()

    def __repr__(self) -> str:
        total = sum(len(v) for v in self._handlers.values())
        return f"<EventBus handlers={total} published={self._publish_count}>"
