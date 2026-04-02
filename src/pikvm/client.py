"""PiKVM Client Library

Hardware-level KVM control via PiKVM API.
"""

import time
import requests
from PIL import Image
from io import BytesIO
from dataclasses import dataclass, field
from typing import Optional, Literal
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


@dataclass
class PiKVMConfig:
    """PiKVM target configuration"""
    url: str
    username: str = "admin"
    password: str = "admin"
    name: str = "default"
    description: str = ""

    # Safety settings
    allowed_apps: list[str] = field(default_factory=list)
    forbidden_regions: list[tuple[int, int, int, int]] = field(default_factory=list)
    read_only: bool = False


class PiKVM:
    """PiKVM hardware control client"""

    def __init__(self, config: PiKVMConfig):
        self.config = config
        self.session = requests.Session()
        self.session.auth = (config.username, config.password)
        self.session.verify = False
        self.session.timeout = 10

        # Track last action for audit
        self._last_action: Optional[dict] = None

    # =========================================================
    # Connection & Status
    # =========================================================

    def health(self) -> bool:
        """Check if PiKVM is reachable"""
        try:
            r = self.session.get(f"{self.config.url}/api/info", timeout=5)
            return r.status_code == 200
        except Exception:
            return False

    def info(self) -> dict:
        """Get PiKVM system info"""
        r = self.session.get(f"{self.config.url}/api/info")
        r.raise_for_status()
        return r.json()

    # =========================================================
    # Screen Capture
    # =========================================================

    def screenshot(self) -> Image.Image:
        """Capture current screen"""
        r = self.session.get(f"{self.config.url}/api/streamer/snapshot")
        r.raise_for_status()
        return Image.open(BytesIO(r.content))

    def screenshot_bytes(self) -> bytes:
        """Capture current screen as JPEG bytes"""
        r = self.session.get(f"{self.config.url}/api/streamer/snapshot")
        r.raise_for_status()
        return r.content

    # =========================================================
    # Mouse Actions
    # =========================================================

    def move(self, x: int, y: int):
        """Move mouse to absolute position"""
        self._hid_event("mouse_move", to={"x": x, "y": y})

    def click(self, x: int, y: int, button: Literal["left", "right", "middle"] = "left"):
        """Click at coordinates"""
        if self.config.read_only:
            raise PermissionError("Target is read-only")

        self._check_forbidden_region(x, y)

        self.move(x, y)
        time.sleep(0.05)
        self._mouse_button(button, True)
        time.sleep(0.05)
        self._mouse_button(button, False)

        self._last_action = {"type": "click", "x": x, "y": y, "button": button}

    def double_click(self, x: int, y: int):
        """Double-click at coordinates"""
        self.click(x, y)
        time.sleep(0.1)
        self.click(x, y)

    def right_click(self, x: int, y: int):
        """Right-click at coordinates"""
        self.click(x, y, button="right")

    def drag(self, from_x: int, from_y: int, to_x: int, to_y: int):
        """Drag from one point to another"""
        if self.config.read_only:
            raise PermissionError("Target is read-only")

        self.move(from_x, from_y)
        time.sleep(0.05)
        self._mouse_button("left", True)
        time.sleep(0.1)
        self.move(to_x, to_y)
        time.sleep(0.05)
        self._mouse_button("left", False)

    def scroll(self, direction: Literal["up", "down"], amount: int = 3):
        """Scroll up or down"""
        delta = -amount if direction == "down" else amount
        self._hid_event("mouse_wheel", delta={"y": delta})

    # =========================================================
    # Keyboard Actions
    # =========================================================

    def type_text(self, text: str, delay: float = 0.02):
        """Type a string of text"""
        if self.config.read_only:
            raise PermissionError("Target is read-only")

        for char in text:
            self._key_press(char)
            time.sleep(delay)

        self._last_action = {"type": "type", "text": text}

    def press_key(self, key: str):
        """Press and release a single key"""
        if self.config.read_only:
            raise PermissionError("Target is read-only")

        self._key_press(key)
        self._last_action = {"type": "key", "key": key}

    def hotkey(self, *keys: str):
        """Press multiple keys together (e.g., hotkey('Control', 'c'))"""
        if self.config.read_only:
            raise PermissionError("Target is read-only")

        # Press all keys
        for key in keys:
            self._hid_event("key", key=key, state=True)
            time.sleep(0.02)

        # Release in reverse order
        for key in reversed(keys):
            self._hid_event("key", key=key, state=False)
            time.sleep(0.02)

        self._last_action = {"type": "hotkey", "keys": keys}

    # =========================================================
    # Special Keys Reference
    # =========================================================

    SPECIAL_KEYS = {
        "enter": "Enter",
        "return": "Enter",
        "tab": "Tab",
        "escape": "Escape",
        "esc": "Escape",
        "backspace": "Backspace",
        "delete": "Delete",
        "space": " ",
        "up": "ArrowUp",
        "down": "ArrowDown",
        "left": "ArrowLeft",
        "right": "ArrowRight",
        "home": "Home",
        "end": "End",
        "pageup": "PageUp",
        "pagedown": "PageDown",
        "ctrl": "Control",
        "control": "Control",
        "alt": "Alt",
        "shift": "Shift",
        "meta": "Meta",
        "win": "Meta",
        "windows": "Meta",
        "f1": "F1", "f2": "F2", "f3": "F3", "f4": "F4",
        "f5": "F5", "f6": "F6", "f7": "F7", "f8": "F8",
        "f9": "F9", "f10": "F10", "f11": "F11", "f12": "F12",
    }

    # =========================================================
    # Internal Methods
    # =========================================================

    def _hid_event(self, event_type: str, **kwargs):
        """Send raw HID event"""
        payload = {"event_type": event_type, **kwargs}
        self.session.post(f"{self.config.url}/api/hid/events", json=payload)

    def _mouse_button(self, button: str, state: bool):
        """Press or release mouse button"""
        self._hid_event("mouse_button", button=button, state=state)

    def _key_press(self, key: str):
        """Press and release a key"""
        # Normalize special keys
        normalized = self.SPECIAL_KEYS.get(key.lower(), key)
        self._hid_event("key", key=normalized, state=True)
        self._hid_event("key", key=normalized, state=False)

    def _check_forbidden_region(self, x: int, y: int):
        """Check if coordinates are in a forbidden region"""
        for (x1, y1, x2, y2) in self.config.forbidden_regions:
            if x1 <= x <= x2 and y1 <= y <= y2:
                raise PermissionError(
                    f"Click at ({x}, {y}) is in forbidden region ({x1}, {y1}, {x2}, {y2})"
                )
