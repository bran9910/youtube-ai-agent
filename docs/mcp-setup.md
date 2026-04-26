# MCP Setup Guide — youtube-ai-agent

## Overview

The MCP (Model Context Protocol) connection uses **Streamable HTTP** transport,
which is the current standard as of April 2026 (SSE is deprecated).

Both Claude Code CLI and OpenClaw connect to the **same endpoint** hosted by n8n
on your VPS.

---

## Prerequisites

- n8n running on your VPS with both workflows imported and **activated**
- `N8N_MCP_TOKEN` generated (see below)
- n8n accessible via HTTPS (required for MCP Streamable HTTP)

## Generate a Secure MCP Token

```bash
openssl rand -base64 32
# Example output: K7x2mP9nQvR4sT8uY1wZ3aB6cD0eF5gH...
```

Save this as `N8N_MCP_TOKEN` in your `.env` file.

> Note: In n8n, configure the MCP Server Trigger node to require this Bearer
> token in the Authorization header.

---

## Claude Code CLI Setup

### Option A: Project-Level Config (Recommended)

Copy the provided MCP config to your project root:

```bash
# From the youtube-ai-agent directory:
cp mcp/.mcp.json .mcp.json
```

Edit `.mcp.json` with your actual values:

```json
{
  "mcpServers": {
    "youtube-agent": {
      "url": "https://your-vps.com:5678/mcp/youtube-agent",
      "headers": {
        "Authorization": "Bearer YOUR_MCP_TOKEN_HERE"
      },
      "transport": "streamable-http"
    }
  }
}
```

Then start Claude Code in the project directory:
```bash
claude
```

Verify the connection:
```
/mcp
```
You should see `youtube-agent` listed with all 7 tools.

### Option B: Global Config

Add to `~/.claude/settings.json`:
```json
{
  "mcpServers": {
    "youtube-agent": {
      "url": "https://your-vps.com:5678/mcp/youtube-agent",
      "headers": {
        "Authorization": "Bearer YOUR_TOKEN"
      },
      "transport": "streamable-http"
    }
  }
}
```

---

## OpenClaw Setup

See `mcp/openclaw-connector.md` for step-by-step instructions.

Quick summary:
1. OpenClaw → Settings → MCP Connectors → Add
2. URL: `https://your-vps.com:5678/mcp/youtube-agent`
3. Transport: `Streamable HTTP`
4. Auth: Bearer Token → your `N8N_MCP_TOKEN`

---

## Getting the Exact Endpoint URL from n8n

After activating the `youtube_ingestion` workflow:

1. Open n8n → workflow editor
2. Click the **MCP Server Trigger** node
3. Right panel shows: **Production URL**

The URL format is:
```
https://your-domain:5678/mcp/{webhookId}
```

In this project, the `webhookId` is set to `youtube-agent`, so the URL is:
```
https://your-domain:5678/mcp/youtube-agent
```

> **Important**: The `youtube_analysis.json` workflow shares the same `webhookId`
> (`youtube-agent`). Both workflows contribute tools to the same MCP endpoint.
> You only need **one URL** for both agents.

---

## Verifying the Connection

### Using curl:
```bash
# List available tools
curl -s \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  "https://your-vps.com:5678/mcp/youtube-agent" \
  -d '{"jsonrpc":"2.0","method":"tools/list","id":1}'
```

Expected response includes `ingest_video`, `get_summary`, etc.

### Using Claude Code:
```
/mcp
```
Shows connected servers and available tools.

### Quick tool test:
In Claude Code, say:
> "Use the search_videos tool with query 'test'"

Expected: `{ "results": [], "total": 0 }` (empty library is fine)

---

## Troubleshooting

| Error | Cause | Fix |
|-------|-------|-----|
| Connection refused | n8n not running | `sudo systemctl start n8n` |
| 404 Not Found | Workflow not activated | Toggle workflow to Active in n8n |
| 401 Unauthorized | Wrong token | Check N8N_MCP_TOKEN in .env and n8n config |
| 405 Method Not Allowed | Normal for GET on MCP endpoint | Use POST with JSON-RPC |
| SSL error | Self-signed cert | Add cert to trust store or use `--insecure` for testing |
| Tools not showing | Both workflows not active | Activate both in n8n |

---

## Network/Firewall Requirements

Your VPS must allow inbound traffic on port 5678 (or your configured n8n port).

```bash
# Check with ufw:
sudo ufw allow 5678/tcp

# Or with iptables:
sudo iptables -A INPUT -p tcp --dport 5678 -j ACCEPT
```

For production, consider putting n8n behind a reverse proxy (nginx/caddy) on port 443.
