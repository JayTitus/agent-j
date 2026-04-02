"""Action Executor - Execute actions with logging and safety"""

import logging
import time
from typing import Optional
from datetime import datetime

from ..pikvm import PiKVM
from ..actions import Action, ActionResult, ActionType, SafetyChecker

logger = logging.getLogger(__name__)


class ActionExecutor:
    """Executes actions on a PiKVM target with safety and logging"""

    def __init__(self, target: PiKVM, safety: Optional[SafetyChecker] = None):
        self.target = target
        self.safety = safety or SafetyChecker()
        self._action_log: list[ActionResult] = []

    def execute(self, action: Action, dry_run: bool = False) -> ActionResult:
        """
        Execute a single action.

        Args:
            action: The action to execute
            dry_run: If True, validate but don't execute

        Returns:
            ActionResult with execution details
        """
        # Safety check
        is_safe, reason = self.safety.check(action)
        if not is_safe:
            result = ActionResult(
                action=action,
                success=False,
                error=f"Safety violation: {reason}"
            )
            self._action_log.append(result)
            return result

        # Confirmation check
        if self.safety.needs_confirmation(action):
            logger.warning(f"Action requires confirmation: {action.to_dict()}")
            # In a real implementation, this would pause and wait for user input
            # For now, we'll just log it

        if dry_run:
            logger.info(f"DRY RUN: {action.to_dict()}")
            return ActionResult(action=action, success=True)

        # Execute
        start = time.time()

        try:
            self._execute_impl(action)
            elapsed = (time.time() - start) * 1000

            result = ActionResult(
                action=action,
                success=True,
                duration_ms=elapsed
            )

        except Exception as e:
            elapsed = (time.time() - start) * 1000
            logger.error(f"Action failed: {e}")

            result = ActionResult(
                action=action,
                success=False,
                error=str(e),
                duration_ms=elapsed
            )

        self._action_log.append(result)
        return result

    def _execute_impl(self, action: Action):
        """Internal action execution"""

        if action.type == ActionType.CLICK:
            logger.debug(f"Clicking at ({action.x}, {action.y})")
            self.target.click(action.x, action.y)

        elif action.type == ActionType.DOUBLE_CLICK:
            logger.debug(f"Double-clicking at ({action.x}, {action.y})")
            self.target.double_click(action.x, action.y)

        elif action.type == ActionType.RIGHT_CLICK:
            logger.debug(f"Right-clicking at ({action.x}, {action.y})")
            self.target.right_click(action.x, action.y)

        elif action.type == ActionType.TYPE:
            # Log truncated text for security
            display_text = action.text[:20] + "..." if len(action.text) > 20 else action.text
            logger.debug(f"Typing: {display_text}")
            self.target.type_text(action.text)

        elif action.type == ActionType.PRESS_KEY:
            key = action.text or action.key
            logger.debug(f"Pressing key: {key}")
            self.target.press_key(key)

        elif action.type == ActionType.HOTKEY:
            logger.debug(f"Hotkey: {action.keys}")
            self.target.hotkey(*action.keys)

        elif action.type == ActionType.SCROLL:
            logger.debug(f"Scrolling {action.direction}")
            self.target.scroll(action.direction, action.amount)

        elif action.type == ActionType.DRAG:
            logger.debug(f"Dragging from ({action.x}, {action.y}) to ({action.to_x}, {action.to_y})")
            self.target.drag(action.x, action.y, action.to_x, action.to_y)

        elif action.type == ActionType.WAIT:
            logger.debug(f"Waiting {action.duration}s")
            time.sleep(action.duration)

        elif action.type == ActionType.SCREENSHOT:
            logger.debug("Screenshot (no-op)")

        else:
            raise ValueError(f"Unknown action type: {action.type}")

    @property
    def action_log(self) -> list[ActionResult]:
        """Get all executed actions"""
        return self._action_log.copy()

    def clear_log(self):
        """Clear action log"""
        self._action_log.clear()
