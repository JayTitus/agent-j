#!/usr/bin/env python3
"""Model Server - Qwen2.5-VL-72B inference endpoint

Runs on DGX Spark (maximus) with 128GB unified memory.
Provides /infer and /action endpoints for the agent.
"""

import os
import re
import torch
import base64
import logging
from io import BytesIO
from PIL import Image
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional
from contextlib import asynccontextmanager

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Config
MODEL_NAME = os.getenv("MODEL_NAME", "Qwen/Qwen2.5-VL-72B-Instruct")

# Global model references
model = None
processor = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load model on startup"""
    global model, processor

    from transformers import Qwen2VLForConditionalGeneration, AutoProcessor

    logger.info(f"Loading model: {MODEL_NAME}")
    logger.info(f"CUDA available: {torch.cuda.is_available()}")
    if torch.cuda.is_available():
        logger.info(f"GPU: {torch.cuda.get_device_name(0)}")
        logger.info(f"GPU Memory: {torch.cuda.get_device_properties(0).total_memory / 1e9:.1f} GB")

    processor = AutoProcessor.from_pretrained(
        MODEL_NAME,
        trust_remote_code=True
    )

    model = Qwen2VLForConditionalGeneration.from_pretrained(
        MODEL_NAME,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        trust_remote_code=True
    )

    logger.info("Model loaded successfully!")
    yield
    logger.info("Shutting down...")


app = FastAPI(title="Agent-J Model Server", lifespan=lifespan)


# =========================================================
# Request/Response Models
# =========================================================

class InferRequest(BaseModel):
    image_b64: str
    instruction: str
    max_tokens: int = 512
    temperature: float = 0.1


class InferResponse(BaseModel):
    response: str
    confidence: float
    model: str
    tokens_generated: int


class ActionResponse(BaseModel):
    action: str  # click, type, scroll, done, error
    x: Optional[int] = None
    y: Optional[int] = None
    text: Optional[str] = None
    direction: Optional[str] = None
    keys: Optional[list[str]] = None
    reasoning: Optional[str] = None
    confidence: float
    raw_response: Optional[str] = None


# =========================================================
# Endpoints
# =========================================================

@app.get("/health")
async def health():
    if model is None:
        raise HTTPException(status_code=503, detail="Model not loaded")

    mem_allocated = torch.cuda.memory_allocated() / 1e9 if torch.cuda.is_available() else 0
    mem_reserved = torch.cuda.memory_reserved() / 1e9 if torch.cuda.is_available() else 0

    return {
        "status": "healthy",
        "model": MODEL_NAME,
        "gpu_memory_allocated_gb": round(mem_allocated, 2),
        "gpu_memory_reserved_gb": round(mem_reserved, 2),
    }


@app.post("/infer", response_model=InferResponse)
async def infer(req: InferRequest):
    """Raw inference - returns model output directly"""
    if model is None:
        raise HTTPException(status_code=503, detail="Model not loaded")

    try:
        img_bytes = base64.b64decode(req.image_b64)
        image = Image.open(BytesIO(img_bytes)).convert("RGB")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid image: {e}")

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "image", "image": image},
                {"type": "text", "text": req.instruction}
            ]
        }
    ]

    text = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = processor(text=[text], images=[image], return_tensors="pt").to(model.device)

    input_len = len(inputs["input_ids"][0])

    with torch.no_grad():
        outputs = model.generate(
            **inputs,
            max_new_tokens=req.max_tokens,
            temperature=req.temperature if req.temperature > 0 else None,
            do_sample=req.temperature > 0
        )

    response_text = processor.decode(outputs[0][input_len:], skip_special_tokens=True)

    return InferResponse(
        response=response_text,
        confidence=0.9,
        model=MODEL_NAME,
        tokens_generated=len(outputs[0]) - input_len
    )


@app.post("/action", response_model=ActionResponse)
async def get_action(req: InferRequest):
    """Structured action inference - returns parsed action"""
    if model is None:
        raise HTTPException(status_code=503, detail="Model not loaded")

    try:
        img_bytes = base64.b64decode(req.image_b64)
        image = Image.open(BytesIO(img_bytes)).convert("RGB")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid image: {e}")

    width, height = image.size

    system_prompt = """You are a GUI automation agent. Your job is to look at the screenshot and determine the SINGLE next action to take.

IMPORTANT RULES:
1. Output EXACTLY ONE action per response
2. Use pixel coordinates for click actions
3. Be precise - click the center of buttons/fields
4. If the task is complete, output DONE
5. If you cannot proceed, output ERROR with reason

OUTPUT FORMAT (use exactly this format):

Reasoning: [Brief explanation of what you see and why you're taking this action]

Action: [ONE of the following]
- CLICK(x, y) - click at pixel coordinates
- TYPE(text) - type the given text (will type into focused field)
- PRESS(key) - press a key (Enter, Tab, Escape, etc.)
- HOTKEY(key1, key2, ...) - press key combination
- SCROLL(up|down) - scroll the page
- WAIT(seconds) - wait for something to load
- DONE - task is complete
- ERROR(reason) - cannot complete task

EXAMPLES:
Reasoning: I see a login form. The username field appears empty and is located at approximately (400, 250).
Action: CLICK(400, 250)

Reasoning: The username field is now focused. I need to type the username.
Action: TYPE(john.doe@example.com)

Reasoning: The form is filled out. I can see the Submit button at (500, 400).
Action: CLICK(500, 400)

Reasoning: The success message "Login complete" is visible. The task is done.
Action: DONE"""

    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": [
                {"type": "image", "image": image},
                {"type": "text", "text": f"Screen size: {width}x{height}\n\nTask: {req.instruction}"}
            ]
        }
    ]

    text = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = processor(text=[text], images=[image], return_tensors="pt").to(model.device)

    with torch.no_grad():
        outputs = model.generate(
            **inputs,
            max_new_tokens=256,
            temperature=0.1,
            do_sample=True
        )

    response = processor.decode(outputs[0][len(inputs["input_ids"][0]):], skip_special_tokens=True)
    logger.info(f"Model response: {response[:500]}")

    # Parse the response
    return parse_action_response(response)


def parse_action_response(response: str) -> ActionResponse:
    """Parse model response into structured action"""

    # Extract reasoning
    reasoning = None
    reasoning_match = re.search(r'Reasoning:\s*(.+?)(?=Action:|$)', response, re.IGNORECASE | re.DOTALL)
    if reasoning_match:
        reasoning = reasoning_match.group(1).strip()

    # Parse CLICK(x, y)
    click_match = re.search(r'CLICK\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)', response, re.IGNORECASE)
    if click_match:
        return ActionResponse(
            action="click",
            x=int(click_match.group(1)),
            y=int(click_match.group(2)),
            reasoning=reasoning,
            confidence=0.9,
            raw_response=response
        )

    # Parse TYPE(text)
    type_match = re.search(r'TYPE\s*\(([^)]+)\)', response, re.IGNORECASE)
    if type_match:
        text = type_match.group(1).strip().strip('"\'')
        return ActionResponse(
            action="type",
            text=text,
            reasoning=reasoning,
            confidence=0.9,
            raw_response=response
        )

    # Parse PRESS(key)
    press_match = re.search(r'PRESS\s*\(([^)]+)\)', response, re.IGNORECASE)
    if press_match:
        key = press_match.group(1).strip().strip('"\'')
        return ActionResponse(
            action="press_key",
            text=key,
            reasoning=reasoning,
            confidence=0.85,
            raw_response=response
        )

    # Parse HOTKEY(keys)
    hotkey_match = re.search(r'HOTKEY\s*\(([^)]+)\)', response, re.IGNORECASE)
    if hotkey_match:
        keys = [k.strip().strip('"\'') for k in hotkey_match.group(1).split(',')]
        return ActionResponse(
            action="hotkey",
            keys=keys,
            reasoning=reasoning,
            confidence=0.85,
            raw_response=response
        )

    # Parse SCROLL(direction)
    scroll_match = re.search(r'SCROLL\s*\(\s*(up|down)\s*\)', response, re.IGNORECASE)
    if scroll_match:
        return ActionResponse(
            action="scroll",
            direction=scroll_match.group(1).lower(),
            reasoning=reasoning,
            confidence=0.9,
            raw_response=response
        )

    # Parse WAIT(seconds)
    wait_match = re.search(r'WAIT\s*\(\s*(\d+(?:\.\d+)?)\s*\)', response, re.IGNORECASE)
    if wait_match:
        return ActionResponse(
            action="wait",
            text=wait_match.group(1),
            reasoning=reasoning,
            confidence=0.95,
            raw_response=response
        )

    # Parse DONE
    if re.search(r'\bDONE\b', response, re.IGNORECASE):
        return ActionResponse(
            action="done",
            reasoning=reasoning,
            confidence=0.95,
            raw_response=response
        )

    # Parse ERROR(reason)
    error_match = re.search(r'ERROR\s*\(([^)]*)\)', response, re.IGNORECASE)
    if error_match:
        return ActionResponse(
            action="error",
            text=error_match.group(1).strip(),
            reasoning=reasoning,
            confidence=0.9,
            raw_response=response
        )

    # Could not parse - return error
    return ActionResponse(
        action="error",
        text=f"Could not parse action from response",
        reasoning=reasoning,
        confidence=0.0,
        raw_response=response
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
