#!/usr/bin/env python3
"""Agent API Server - REST API for GUI automation"""

import os
import yaml
import base64
import logging
import asyncio
from io import BytesIO
from datetime import datetime
from typing import Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel

from ..pikvm import PiKVM, PiKVMConfig
from ..actions import SafetyConfig, SafetyLevel
from .core import Agent, AgentConfig, TaskResult

logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO")),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

# Config
MODEL_URL = os.getenv("MODEL_URL", "http://model:8000")
CONFIG_PATH = os.getenv("CONFIG_PATH", "/config/targets.yaml")
SAFETY_MODE = os.getenv("SAFETY_MODE", "strict")

# State
targets: dict[str, PiKVM] = {}
agents: dict[str, Agent] = {}
tasks: dict[str, TaskResult] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load configuration on startup"""
    load_targets()
    yield
    logger.info("Shutting down...")


app = FastAPI(
    title="Agent-J",
    description="Vision-based GUI Automation Agent",
    version="0.1.0",
    lifespan=lifespan
)


# =========================================================
# Request/Response Models
# =========================================================

class TaskRequest(BaseModel):
    target: str
    instruction: str
    max_steps: int = 50
    dry_run: bool = False


class TaskResponse(BaseModel):
    task_id: str
    status: str
    target: str
    instruction: str


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    success: Optional[bool]
    steps: int
    error: Optional[str]
    duration_seconds: Optional[float]
    actions: list[dict]


class TargetInfo(BaseModel):
    name: str
    url: str
    healthy: bool
    read_only: bool


class ActionRequest(BaseModel):
    target: str
    action: str
    x: Optional[int] = None
    y: Optional[int] = None
    text: Optional[str] = None
    keys: Optional[list[str]] = None


# =========================================================
# Configuration
# =========================================================

def load_targets():
    """Load targets from config file"""
    global targets, agents

    if not os.path.exists(CONFIG_PATH):
        logger.warning(f"Config not found: {CONFIG_PATH}")
        return

    with open(CONFIG_PATH) as f:
        config = yaml.safe_load(f)

    safety_level = SafetyLevel(SAFETY_MODE)

    for name, cfg in config.get("targets", {}).items():
        pikvm_config = PiKVMConfig(
            url=cfg["url"],
            username=cfg.get("username", "admin"),
            password=cfg.get("password", "admin"),
            name=name,
            description=cfg.get("description", ""),
            read_only=cfg.get("read_only", False),
        )

        targets[name] = PiKVM(pikvm_config)

        # Create agent for this target
        agent_config = AgentConfig(
            model_url=MODEL_URL,
            max_steps=cfg.get("max_steps", 50),
            safety=SafetyConfig(level=safety_level)
        )
        agents[name] = Agent(targets[name], agent_config)

        logger.info(f"Loaded target: {name} ({cfg['url']})")


# =========================================================
# Endpoints
# =========================================================

@app.get("/health")
async def health():
    """Health check"""
    return {
        "status": "healthy",
        "targets": len(targets),
        "active_tasks": len([t for t in tasks.values() if t.completed_at is None])
    }


@app.get("/targets", response_model=list[TargetInfo])
async def list_targets():
    """List all available targets"""
    return [
        TargetInfo(
            name=name,
            url=kvm.config.url,
            healthy=kvm.health(),
            read_only=kvm.config.read_only
        )
        for name, kvm in targets.items()
    ]


@app.get("/targets/{name}")
async def get_target(name: str):
    """Get target details"""
    if name not in targets:
        raise HTTPException(404, f"Target not found: {name}")

    kvm = targets[name]
    return {
        "name": name,
        "url": kvm.config.url,
        "description": kvm.config.description,
        "healthy": kvm.health(),
        "read_only": kvm.config.read_only,
    }


@app.post("/targets/{name}/screenshot")
async def screenshot(name: str):
    """Capture screenshot from target"""
    if name not in targets:
        raise HTTPException(404, f"Target not found: {name}")

    try:
        img = targets[name].screenshot()
        buffer = BytesIO()
        img.save(buffer, format="PNG")
        return {
            "image_b64": base64.b64encode(buffer.getvalue()).decode(),
            "width": img.width,
            "height": img.height,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(500, f"Screenshot failed: {e}")


@app.post("/task", response_model=TaskResponse)
async def create_task(req: TaskRequest, background_tasks: BackgroundTasks):
    """
    Create and run a new automation task.

    The task runs in the background. Use GET /task/{task_id} to check status.
    """
    if req.target not in targets:
        raise HTTPException(404, f"Target not found: {req.target}")

    agent = agents[req.target]
    task_id = f"{req.target}_{int(datetime.now().timestamp())}"

    # Initialize task result
    tasks[task_id] = TaskResult(
        task_id=task_id,
        instruction=req.instruction,
        success=False,
        steps=0,
        actions=[]
    )

    # Run in background
    background_tasks.add_task(run_task, task_id, agent, req)

    return TaskResponse(
        task_id=task_id,
        status="running",
        target=req.target,
        instruction=req.instruction
    )


async def run_task(task_id: str, agent: Agent, req: TaskRequest):
    """Background task execution"""
    try:
        # Run synchronously in thread pool
        result = await asyncio.to_thread(
            agent.run,
            req.instruction,
            dry_run=req.dry_run
        )
        tasks[task_id] = result
    except Exception as e:
        logger.exception(f"Task {task_id} failed")
        tasks[task_id].error = str(e)
        tasks[task_id].completed_at = datetime.now()


@app.get("/task/{task_id}", response_model=TaskStatusResponse)
async def get_task(task_id: str):
    """Get task status and results"""
    if task_id not in tasks:
        raise HTTPException(404, f"Task not found: {task_id}")

    result = tasks[task_id]

    return TaskStatusResponse(
        task_id=result.task_id,
        status="completed" if result.completed_at else "running",
        success=result.success,
        steps=result.steps,
        error=result.error,
        duration_seconds=result.duration_seconds if result.completed_at else None,
        actions=[a.to_dict() for a in result.actions]
    )


@app.post("/action")
async def execute_action(req: ActionRequest):
    """
    Execute a single action on a target.

    Use this for direct control without the full agent loop.
    """
    if req.target not in targets:
        raise HTTPException(404, f"Target not found: {req.target}")

    kvm = targets[req.target]

    try:
        if req.action == "click":
            kvm.click(req.x, req.y)
        elif req.action == "double_click":
            kvm.double_click(req.x, req.y)
        elif req.action == "right_click":
            kvm.right_click(req.x, req.y)
        elif req.action == "type":
            kvm.type_text(req.text)
        elif req.action == "press_key":
            kvm.press_key(req.text)
        elif req.action == "hotkey":
            kvm.hotkey(*req.keys)
        elif req.action == "scroll_up":
            kvm.scroll("up")
        elif req.action == "scroll_down":
            kvm.scroll("down")
        else:
            raise HTTPException(400, f"Unknown action: {req.action}")

        return {"success": True, "action": req.action}

    except PermissionError as e:
        raise HTTPException(403, str(e))
    except Exception as e:
        raise HTTPException(500, str(e))


# =========================================================
# Main
# =========================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
