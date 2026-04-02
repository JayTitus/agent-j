# Computer Use Guide

This document explains how the vision-based GUI automation works and how to use it safely.

## How Computer Use Works

```
┌─────────────────────────────────────────────────────────────────┐
│                    THE AGENT LOOP                               │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   1. SCREENSHOT                                                 │
│      │                                                          │
│      │  PiKVM captures the target screen                       │
│      ▼                                                          │
│   2. VISION MODEL                                               │
│      │                                                          │
│      │  Qwen2.5-VL-72B analyzes the image:                     │
│      │  - Identifies UI elements (buttons, fields, text)       │
│      │  - Understands the current state                        │
│      │  - Decides the next action                              │
│      ▼                                                          │
│   3. SAFETY CHECK                                               │
│      │                                                          │
│      │  Validates the action against safety rules:             │
│      │  - Is this action type allowed?                         │
│      │  - Is the click in a forbidden region?                  │
│      │  - Does the text contain dangerous patterns?            │
│      │  - Are we within rate limits?                           │
│      ▼                                                          │
│   4. EXECUTE                                                    │
│      │                                                          │
│      │  PiKVM injects the input via USB HID:                   │
│      │  - Mouse movements and clicks                           │
│      │  - Keyboard input                                       │
│      ▼                                                          │
│   5. WAIT & REPEAT                                              │
│                                                                 │
│      Wait for UI to respond, then loop back to step 1          │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

## Giving Instructions

The agent understands natural language instructions. Be specific about:
- **What** you want to accomplish
- **Where** (which application, which field)
- **What success looks like**

### Good Instructions

```
"Open Notepad and type 'Hello World'"
- Clear application target
- Specific action
- Known completion state

"In the ServiceNow ticket INC0012345, add a comment saying 'Resolved - password reset complete' and set status to Resolved"
- Specific ticket identifier
- Exact text to enter
- Clear end state

"Click the Start menu, search for 'Calculator', and open it"
- Step-by-step guidance
- Clear progression
```

### Poor Instructions

```
"Fix the thing"
- What thing? Fix how?

"Do some work"
- Too vague

"Clean up the desktop"
- Ambiguous - delete files? Arrange icons?
```

## Safety System

### Three Safety Levels

| Level | Behavior |
|-------|----------|
| **strict** | Confirms destructive actions, blocks dangerous patterns, logs everything |
| **normal** | Blocks dangerous patterns, logs everything, auto-executes safe actions |
| **permissive** | Minimal restrictions, full logging (use with caution) |

### What Gets Blocked

1. **Dangerous Text Patterns**
   - `rm -rf` - recursive delete
   - `format` - disk formatting
   - `shutdown/reboot` - system commands
   - `password`, `api_key`, `secret`, `token` - credentials

2. **Dangerous Hotkeys**
   - `Alt+F4` - close window
   - `Ctrl+Alt+Delete` - system interrupt
   - `Ctrl+W/Q` - close app/tab
   - `Win+R` - run dialog

3. **Forbidden Screen Regions**
   - System tray (default: top-left 100x40 pixels)
   - Custom regions per target

4. **Rate Limits**
   - Max 60 actions per minute
   - Max 5 clicks per second

### Dry Run Mode

Test instructions without executing:

```bash
curl -X POST http://localhost:8080/task \
  -H "Content-Type: application/json" \
  -d '{
    "target": "helpdesk",
    "instruction": "Open Notepad",
    "dry_run": true
  }'
```

The agent will:
- Capture screenshots
- Decide actions
- Log what it *would* do
- NOT actually click or type

### Read-Only Targets

Configure targets as read-only for observation:

```yaml
targets:
  monitoring:
    url: https://192.168.1.102
    read_only: true  # Only screenshots allowed
```

## API Usage

### Run a Task

```bash
# Start a task
curl -X POST http://localhost:8080/task \
  -d '{"target": "helpdesk", "instruction": "Open Notepad and type Hello"}'

# Response
{
  "task_id": "helpdesk_1234567890",
  "status": "running",
  "target": "helpdesk",
  "instruction": "Open Notepad and type Hello"
}
```

### Check Task Status

```bash
curl http://localhost:8080/task/helpdesk_1234567890

# Response
{
  "task_id": "helpdesk_1234567890",
  "status": "completed",
  "success": true,
  "steps": 5,
  "error": null,
  "duration_seconds": 12.5,
  "actions": [
    {"type": "click", "x": 50, "y": 950, "confidence": 0.95},
    {"type": "type", "text": "notepad", "confidence": 0.9},
    ...
  ]
}
```

### Direct Actions

For single actions without the full agent loop:

```bash
# Click
curl -X POST http://localhost:8080/action \
  -d '{"target": "helpdesk", "action": "click", "x": 500, "y": 300}'

# Type
curl -X POST http://localhost:8080/action \
  -d '{"target": "helpdesk", "action": "type", "text": "Hello World"}'

# Screenshot
curl -X POST http://localhost:8080/targets/helpdesk/screenshot
```

## Best Practices

### 1. Start with Dry Run
Always test new instructions in dry run mode first.

### 2. Use Specific Instructions
The more specific your instruction, the better the results.

### 3. Set Appropriate Safety Levels
- Production: `strict`
- Testing: `normal`
- Development only: `permissive`

### 4. Define Forbidden Regions
Block sensitive areas of the screen:

```python
SafetyConfig(
    forbidden_regions=[
        (0, 0, 100, 40),      # System tray
        (1800, 0, 1920, 40),  # Close buttons
    ]
)
```

### 5. Monitor the Logs
Watch the agent logs during execution:

```bash
docker compose logs -f agent
```

### 6. Set Max Steps
Limit runaway automation:

```json
{"target": "helpdesk", "instruction": "...", "max_steps": 20}
```

## Troubleshooting

### Agent gets stuck in a loop
- Reduce `max_steps`
- Make instruction more specific
- Check if UI is responding

### Actions aren't executing
- Check PiKVM connection: `GET /targets`
- Verify USB cable is in OTG port
- Try direct action to test: `POST /action`

### Model confidence is low
- Screen may be complex or unfamiliar
- Try breaking task into smaller steps
- Check if screen resolution matches training

### Safety violations
- Check which rule triggered: look at error message
- Adjust safety config if appropriate
- Use dry run to debug

## Architecture Reference

```
┌─────────────────────────────────────────────────────────────────┐
│                        AGENT-J                                  │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌──────────────┐     ┌──────────────┐     ┌──────────────┐   │
│  │    Agent     │────▶│   Safety     │────▶│   Executor   │   │
│  │    Core      │     │   Checker    │     │              │   │
│  └──────┬───────┘     └──────────────┘     └──────┬───────┘   │
│         │                                          │           │
│         │ instruction                              │ actions   │
│         ▼                                          ▼           │
│  ┌──────────────┐                          ┌──────────────┐   │
│  │    Model     │                          │    PiKVM     │   │
│  │   Server     │                          │    Client    │   │
│  │ (Qwen-72B)   │                          │              │   │
│  └──────────────┘                          └──────────────┘   │
│         │                                          │           │
│         │ HTTP API                                 │ REST API  │
│         ▼                                          ▼           │
│  ┌──────────────┐                          ┌──────────────┐   │
│  │  DGX Spark   │                          │   PiKVM V4   │   │
│  │   (GPU)      │                          │    Mini      │   │
│  └──────────────┘                          └──────────────┘   │
│                                                    │           │
│                                             HDMI + USB         │
│                                                    ▼           │
│                                            ┌──────────────┐   │
│                                            │    Target    │   │
│                                            │ Workstation  │   │
│                                            └──────────────┘   │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```
