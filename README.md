# Agent-J

Vision-based GUI automation agent using PiKVM hardware and local LLMs.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         AGENT-J                                 │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   ┌─────────────┐     ┌─────────────┐     ┌─────────────────┐  │
│   │   PiKVM     │────▶│   Agent     │────▶│   Model Server  │  │
│   │   Targets   │◀────│   Core      │◀────│   (Qwen-72B)    │  │
│   └─────────────┘     └─────────────┘     └─────────────────┘  │
│                              │                                  │
│                              ▼                                  │
│                       ┌─────────────┐                          │
│                       │  Actions &  │                          │
│                       │  Workflows  │                          │
│                       └─────────────┘                          │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

## Project Structure

```
agent-j/
├── src/                    # Source code
│   ├── agent/              # Core agent logic
│   ├── actions/            # Action types and safety
│   ├── pikvm/              # PiKVM client library
│   └── workflows/          # Composable workflows
├── config/                 # Target configuration
├── docs/                   # Documentation
├── tests/                  # Test suite
└── forge -> ../source/forge   # Deployment infrastructure (symlink)
```

## Deployment

Deployment is handled through [forge](./forge). The agent-j stack is defined in `forge/workers/agent-j/`.

### Deploy to Maximus (DGX Spark)

```bash
# Using forge deploy script
./forge/scripts/deploy-agent-j.sh --server maximus

# Or manually
cd forge/workers/agent-j
cp .env.example .env
# Edit .env and config/targets.yaml
docker compose up -d
```

### Download Model First (Optional)

```bash
./forge/scripts/deploy-agent-j.sh --server maximus --download-model
```

## Quick Start

```bash
# Check health
curl http://maximus:8080/health

# List PiKVM targets
curl http://maximus:8080/targets

# Run a task
curl -X POST http://maximus:8080/task \
  -H "Content-Type: application/json" \
  -d '{
    "target": "helpdesk",
    "instruction": "Open Notepad and type Hello World"
  }'
```

## Safety Features

- **Dry run mode** - Test without executing
- **Action allowlists** - Restrict action types per target
- **Region restrictions** - Prevent clicks in dangerous areas
- **Text filtering** - Block dangerous commands
- **Rate limiting** - Prevent runaway automation
- **Full audit logging** - Record everything

See [docs/COMPUTER_USE.md](docs/COMPUTER_USE.md) for details.

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Run locally (without Docker)
python -m src.agent.server
```

## Links

- [Computer Use Guide](docs/COMPUTER_USE.md)
- [Forge Deployment](forge/workers/agent-j/README.md)
- [PiKVM Documentation](https://docs.pikvm.org/)
