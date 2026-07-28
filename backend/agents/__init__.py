"""
backend/agents/__init__.py
==========================
Public API surface for the RescueNet AI agent layer.

Import the agents and their primary input / output models from this
module to keep consumer code independent of internal file organisation.

Quick start::

    from backend.agents import (
        FoodAnalysisAgent,
        FoodAnalysisInput,
        MatchingAgent,
        MatchingInput,
        Receiver,
        NotificationAgent,
        NotificationInput,
        AgentConfig,
    )
"""

from backend.agents.base_agent import (
    AgentConfig,
    AgentException,
    AgentExecutionError,
    AgentResult,
    AgentTimeoutError,
    AgentValidationError,
    BaseAgent,
    HealthStatus,
)
from backend.agents.food_analysis_agent import (
    FoodAnalysisAgent,
    FoodAnalysisInput,
    FoodAnalysisOutput,
)
from backend.agents.matching_agent import (
    MatchResult,
    MatchingAgent,
    MatchingInput,
    Receiver,
)
from backend.agents.notification_agent import (
    ChannelAdapter,
    DeliveryReceipt,
    NotificationAgent,
    NotificationInput,
    NotificationLog,
    StubEmailAdapter,
    StubPushAdapter,
    StubSmsAdapter,
)

__all__ = [
    # Base layer
    "AgentConfig",
    "AgentException",
    "AgentExecutionError",
    "AgentResult",
    "AgentTimeoutError",
    "AgentValidationError",
    "BaseAgent",
    "HealthStatus",
    # Food analysis
    "FoodAnalysisAgent",
    "FoodAnalysisInput",
    "FoodAnalysisOutput",
    # Matching
    "MatchingAgent",
    "MatchingInput",
    "MatchResult",
    "Receiver",
    # Notifications
    "NotificationAgent",
    "NotificationInput",
    "DeliveryReceipt",
    "NotificationLog",
    "ChannelAdapter",
    "StubEmailAdapter",
    "StubSmsAdapter",
    "StubPushAdapter",
]
