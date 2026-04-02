"""Agent Core - The main agent loop"""

import base64
import logging
import time
import httpx
from io import BytesIO
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime

from ..pikvm import PiKVM, PiKVMConfig
from ..actions import Action, ActionResult, ActionType, SafetyChecker, SafetyConfig

logger = logging.getLogger(__name__)


@dataclass
class AgentConfig:
    """Agent configuration"""
    model_url: str = "http://localhost:8000"
    max_steps: int = 50
    step_delay: float = 1.0
    screenshot_after_action: bool = True
    safety: SafetyConfig = field(default_factory=SafetyConfig)


@dataclass
class TaskResult:
    """Result of a completed task"""
    task_id: str
    instruction: str
    success: bool
    steps: int
    actions: list[ActionResult]
    error: Optional[str] = None
    started_at: datetime = field(default_factory=datetime.now)
    completed_at: Optional[datetime] = None
    duration_seconds: float = 0.0


class Agent:
    """Vision-based GUI automation agent"""

    def __init__(self, target: PiKVM, config: Optional[AgentConfig] = None):
        self.target = target
        self.config = config or AgentConfig()
        self.safety = SafetyChecker(self.config.safety)
        self._http = httpx.Client(timeout=60)
        self._task_counter = 0

    def run(self, instruction: str, dry_run: bool = False) -> TaskResult:
        """
        Execute a task on the target.

        Args:
            instruction: Natural language description of what to do
            dry_run: If True, don't execute actions, just log what would happen

        Returns:
            TaskResult with execution details
        """
        self._task_counter += 1
        task_id = f"task_{self._task_counter}_{int(time.time())}"

        logger.info(f"[{task_id}] Starting task: {instruction}")

        result = TaskResult(
            task_id=task_id,
            instruction=instruction,
            success=False,
            steps=0,
            actions=[]
        )

        try:
            for step in range(self.config.max_steps):
                result.steps = step + 1
                logger.info(f"[{task_id}] Step {step + 1}/{self.config.max_steps}")

                # Get screenshot
                screenshot = self.target.screenshot()
                logger.debug(f"[{task_id}] Screenshot: {screenshot.size}")

                # Get action from model
                action = self._get_action(screenshot, instruction)
                logger.info(f"[{task_id}] Action: {action.type.value} (confidence: {action.confidence:.2f})")

                if action.reasoning:
                    logger.info(f"[{task_id}] Reasoning: {action.reasoning}")

                # Check for completion
                if action.type == ActionType.DONE:
                    logger.info(f"[{task_id}] Task completed successfully")
                    result.success = True
                    break

                if action.type == ActionType.ERROR:
                    logger.error(f"[{task_id}] Task failed: {action.text}")
                    result.error = action.text
                    break

                # Safety check
                is_safe, reason = self.safety.check(action)
                if not is_safe:
                    logger.warning(f"[{task_id}] Safety violation: {reason}")
                    result.error = f"Safety violation: {reason}"
                    break

                # Execute action
                if dry_run:
                    logger.info(f"[{task_id}] DRY RUN - would execute: {action.to_dict()}")
                    action_result = ActionResult(action=action, success=True)
                else:
                    action_result = self._execute_action(action)

                result.actions.append(action_result)

                if not action_result.success:
                    logger.error(f"[{task_id}] Action failed: {action_result.error}")
                    result.error = action_result.error
                    break

                # Wait before next step
                time.sleep(self.config.step_delay)

            else:
                # Max steps reached
                logger.warning(f"[{task_id}] Max steps ({self.config.max_steps}) reached")
                result.error = "Max steps reached"

        except Exception as e:
            logger.exception(f"[{task_id}] Unexpected error")
            result.error = str(e)

        result.completed_at = datetime.now()
        result.duration_seconds = (result.completed_at - result.started_at).total_seconds()

        logger.info(
            f"[{task_id}] Finished: success={result.success}, "
            f"steps={result.steps}, duration={result.duration_seconds:.1f}s"
        )

        return result

    def _get_action(self, screenshot, instruction: str) -> Action:
        """Get next action from model"""

        # Encode screenshot
        buffer = BytesIO()
        screenshot.save(buffer, format="JPEG", quality=85)
        img_b64 = base64.b64encode(buffer.getvalue()).decode()

        # Call model server
        response = self._http.post(
            f"{self.config.model_url}/action",
            json={
                "image_b64": img_b64,
                "instruction": instruction
            }
        )
        response.raise_for_status()
        data = response.json()

        # Convert to Action
        action_type = ActionType(data["action"])

        return Action(
            type=action_type,
            x=data.get("x"),
            y=data.get("y"),
            text=data.get("text"),
            direction=data.get("direction"),
            keys=data.get("keys"),
            reasoning=data.get("reasoning"),
            confidence=data.get("confidence", 0.0),
            raw_response=data.get("raw_response"),
        )

    def _execute_action(self, action: Action) -> ActionResult:
        """Execute an action on the target"""
        start = time.time()

        try:
            if action.type == ActionType.CLICK:
                self.target.click(action.x, action.y)

            elif action.type == ActionType.DOUBLE_CLICK:
                self.target.double_click(action.x, action.y)

            elif action.type == ActionType.RIGHT_CLICK:
                self.target.right_click(action.x, action.y)

            elif action.type == ActionType.TYPE:
                self.target.type_text(action.text)

            elif action.type == ActionType.PRESS_KEY:
                self.target.press_key(action.text or action.key)

            elif action.type == ActionType.HOTKEY:
                self.target.hotkey(*action.keys)

            elif action.type == ActionType.SCROLL:
                self.target.scroll(action.direction, action.amount)

            elif action.type == ActionType.DRAG:
                self.target.drag(action.x, action.y, action.to_x, action.to_y)

            elif action.type == ActionType.WAIT:
                time.sleep(action.duration)

            elif action.type == ActionType.SCREENSHOT:
                pass  # Already captured

            elapsed = (time.time() - start) * 1000

            return ActionResult(
                action=action,
                success=True,
                duration_ms=elapsed
            )

        except Exception as e:
            elapsed = (time.time() - start) * 1000
            return ActionResult(
                action=action,
                success=False,
                error=str(e),
                duration_ms=elapsed
            )
