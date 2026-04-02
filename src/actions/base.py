"""Base action definitions"""

from enum import Enum
from dataclasses import dataclass, field
from typing import Optional, Any
from datetime import datetime


class ActionType(Enum):
    """Types of actions the agent can perform"""
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    RIGHT_CLICK = "right_click"
    TYPE = "type"
    PRESS_KEY = "press_key"
    HOTKEY = "hotkey"
    SCROLL = "scroll"
    DRAG = "drag"
    WAIT = "wait"
    SCREENSHOT = "screenshot"
    DONE = "done"
    ERROR = "error"


@dataclass
class Action:
    """Represents an action to be executed"""
    type: ActionType

    # Click/drag coordinates
    x: Optional[int] = None
    y: Optional[int] = None
    to_x: Optional[int] = None
    to_y: Optional[int] = None

    # Text/key input
    text: Optional[str] = None
    key: Optional[str] = None
    keys: Optional[list[str]] = None

    # Scroll
    direction: Optional[str] = None
    amount: int = 3

    # Wait
    duration: float = 1.0

    # Metadata
    reasoning: Optional[str] = None
    confidence: float = 0.0
    raw_response: Optional[str] = None

    # Timestamp
    created_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict:
        """Convert to dictionary for logging/serialization"""
        return {
            "type": self.type.value,
            "x": self.x,
            "y": self.y,
            "text": self.text[:50] if self.text else None,  # Truncate for logs
            "key": self.key,
            "keys": self.keys,
            "confidence": self.confidence,
            "reasoning": self.reasoning,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class ActionResult:
    """Result of executing an action"""
    action: Action
    success: bool
    error: Optional[str] = None
    screenshot_after: Optional[bytes] = None
    executed_at: datetime = field(default_factory=datetime.now)
    duration_ms: float = 0.0

    def to_dict(self) -> dict:
        return {
            "action": self.action.to_dict(),
            "success": self.success,
            "error": self.error,
            "executed_at": self.executed_at.isoformat(),
            "duration_ms": self.duration_ms,
        }
