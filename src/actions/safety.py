"""Safety System - Prevents dangerous actions

This module implements multiple layers of safety:
1. Action allowlists - only permit specific action types
2. Region restrictions - prevent clicks in dangerous areas
3. Text filtering - block dangerous commands
4. Rate limiting - prevent runaway automation
5. Confirmation mode - require human approval
"""

import re
import logging
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime, timedelta

from .base import Action, ActionType

logger = logging.getLogger(__name__)


class SafetyLevel(Enum):
    """Safety enforcement levels"""
    STRICT = "strict"      # Confirm destructive actions, block dangerous patterns
    NORMAL = "normal"      # Block dangerous patterns, log everything
    PERMISSIVE = "permissive"  # Minimal restrictions, full logging


class SafetyViolation(Exception):
    """Raised when an action violates safety rules"""
    def __init__(self, message: str, action: Action, rule: str):
        super().__init__(message)
        self.action = action
        self.rule = rule


@dataclass
class SafetyConfig:
    """Safety configuration for a target"""
    level: SafetyLevel = SafetyLevel.STRICT

    # Allowed action types (empty = all allowed)
    allowed_actions: list[ActionType] = field(default_factory=list)

    # Forbidden screen regions (x1, y1, x2, y2)
    # Common: system tray, close buttons, etc.
    forbidden_regions: list[tuple[int, int, int, int]] = field(default_factory=list)

    # Forbidden text patterns (regex)
    forbidden_text_patterns: list[str] = field(default_factory=lambda: [
        r"rm\s+-rf",           # Delete commands
        r"format\s+[a-z]:",    # Format drive
        r"del\s+/[sf]",        # Windows delete
        r"shutdown",           # Shutdown commands
        r"reboot",
        r"password",           # Typing passwords (use secure input)
        r"api[_-]?key",
        r"secret",
        r"token",
    ])

    # Rate limiting
    max_actions_per_minute: int = 60
    max_clicks_per_second: int = 5

    # Confirmation required for these action types
    confirm_actions: list[ActionType] = field(default_factory=lambda: [
        ActionType.HOTKEY,  # Hotkeys can be destructive
    ])

    # Dangerous hotkey combinations
    dangerous_hotkeys: list[tuple[str, ...]] = field(default_factory=lambda: [
        ("Alt", "F4"),          # Close window
        ("Control", "Alt", "Delete"),
        ("Control", "Shift", "Escape"),  # Task manager
        ("Meta", "r"),          # Run dialog
        ("Control", "w"),       # Close tab
        ("Control", "q"),       # Quit app
    ])


class SafetyChecker:
    """Validates actions against safety rules"""

    def __init__(self, config: Optional[SafetyConfig] = None):
        self.config = config or SafetyConfig()
        self._action_times: list[datetime] = []
        self._pending_confirmation: Optional[Action] = None

    def check(self, action: Action) -> tuple[bool, Optional[str]]:
        """
        Check if action is safe to execute.

        Returns:
            (is_safe, reason) - True if safe, False with reason if not
        """
        try:
            self._check_action_type(action)
            self._check_rate_limit(action)
            self._check_region(action)
            self._check_text(action)
            self._check_hotkey(action)

            # Record action time for rate limiting
            self._action_times.append(datetime.now())
            self._cleanup_old_times()

            return True, None

        except SafetyViolation as e:
            logger.warning(f"Safety violation: {e.message} (rule: {e.rule})")
            return False, e.message

    def _check_action_type(self, action: Action):
        """Check if action type is allowed"""
        if not self.config.allowed_actions:
            return  # All allowed if list is empty

        if action.type not in self.config.allowed_actions:
            raise SafetyViolation(
                f"Action type '{action.type.value}' not in allowlist",
                action,
                "allowed_actions"
            )

    def _check_rate_limit(self, action: Action):
        """Check rate limits"""
        now = datetime.now()
        minute_ago = now - timedelta(minutes=1)

        # Count actions in last minute
        recent = [t for t in self._action_times if t > minute_ago]
        if len(recent) >= self.config.max_actions_per_minute:
            raise SafetyViolation(
                f"Rate limit exceeded: {len(recent)} actions in last minute",
                action,
                "rate_limit"
            )

        # Check click rate
        if action.type in (ActionType.CLICK, ActionType.DOUBLE_CLICK, ActionType.RIGHT_CLICK):
            second_ago = now - timedelta(seconds=1)
            recent_clicks = [t for t in self._action_times if t > second_ago]
            if len(recent_clicks) >= self.config.max_clicks_per_second:
                raise SafetyViolation(
                    f"Click rate exceeded: {len(recent_clicks)} clicks in last second",
                    action,
                    "click_rate"
                )

    def _check_region(self, action: Action):
        """Check if click is in forbidden region"""
        if action.x is None or action.y is None:
            return

        for (x1, y1, x2, y2) in self.config.forbidden_regions:
            if x1 <= action.x <= x2 and y1 <= action.y <= y2:
                raise SafetyViolation(
                    f"Click at ({action.x}, {action.y}) in forbidden region",
                    action,
                    "forbidden_region"
                )

    def _check_text(self, action: Action):
        """Check if typed text contains forbidden patterns"""
        if action.type != ActionType.TYPE or not action.text:
            return

        text_lower = action.text.lower()
        for pattern in self.config.forbidden_text_patterns:
            if re.search(pattern, text_lower, re.IGNORECASE):
                raise SafetyViolation(
                    f"Text contains forbidden pattern: {pattern}",
                    action,
                    "forbidden_text"
                )

    def _check_hotkey(self, action: Action):
        """Check if hotkey is dangerous"""
        if action.type != ActionType.HOTKEY or not action.keys:
            return

        # Normalize key names
        keys = tuple(k.lower() for k in action.keys)

        for dangerous in self.config.dangerous_hotkeys:
            dangerous_lower = tuple(k.lower() for k in dangerous)
            if set(keys) == set(dangerous_lower):
                raise SafetyViolation(
                    f"Dangerous hotkey combination: {action.keys}",
                    action,
                    "dangerous_hotkey"
                )

    def _cleanup_old_times(self):
        """Remove action times older than 1 minute"""
        cutoff = datetime.now() - timedelta(minutes=1)
        self._action_times = [t for t in self._action_times if t > cutoff]

    def needs_confirmation(self, action: Action) -> bool:
        """Check if action requires human confirmation"""
        if self.config.level != SafetyLevel.STRICT:
            return False
        return action.type in self.config.confirm_actions

    def confirm(self, action: Action) -> bool:
        """Mark action as confirmed (called after human approval)"""
        self._pending_confirmation = None
        return True


# =========================================================
# Pre-built Safety Profiles
# =========================================================

def strict_safety() -> SafetyConfig:
    """Strict safety for production use"""
    return SafetyConfig(
        level=SafetyLevel.STRICT,
        max_actions_per_minute=30,
        max_clicks_per_second=2,
    )


def helpdesk_safety() -> SafetyConfig:
    """Safety profile for help desk automation"""
    return SafetyConfig(
        level=SafetyLevel.NORMAL,
        allowed_actions=[
            ActionType.CLICK,
            ActionType.TYPE,
            ActionType.PRESS_KEY,
            ActionType.SCROLL,
            ActionType.SCREENSHOT,
            ActionType.WAIT,
            ActionType.DONE,
        ],
        forbidden_regions=[
            (0, 0, 100, 40),  # Top-left system area
        ],
        max_actions_per_minute=60,
    )


def readonly_safety() -> SafetyConfig:
    """Read-only mode - only screenshots allowed"""
    return SafetyConfig(
        level=SafetyLevel.STRICT,
        allowed_actions=[
            ActionType.SCREENSHOT,
        ],
    )
