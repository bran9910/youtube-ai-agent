# OpenClaw MCP Connector — Setup Guide

## Overview

OpenClaw connects to the same n8n MCP endpoint as Claude Code CLI.
You only need to configure the connection URL and token once.

> **Status (2026-04-26):** The youtube-agent MCP is already wired in `~/.openclaw/openclaw.json` under `mcp.servers`. Gemini 2.5 Flash and Pro are available via the OpenRouter provider already configured.

## Prerequisites

- n8n running and both workflows active (see `docs/n8n-setup.md`)
- MCP token generated (see `.env.example` → `N8N_MCP_TOKEN`)

## Steps

### 1. Retrieve the MCP Endpoint URL

After activating the `youtube_ingestion` workflow in n8n:

1. Open the workflow in n8n editor
2. Click on the **MCP Server Trigger** node
3. In the right panel, copy the **Production URL**

It will look like:
```
https://your-vps-domain.com:5678/mcp/youtube-agent
```

> Note: Both workflows share the same MCP path — only one URL needed.

### 2. Add the MCP Connector in OpenClaw

1. Open OpenClaw → Settings → MCP Connectors
2. Click **"Add Connector"**
3. Fill in the fields:

| Field | Value |
|-------|-------|
| **Name** | `youtube-agent` |
| **URL** | `https://your-vps-domain.com:5678/mcp/youtube-agent` |
| **Transport** | `Streamable HTTP` |
| **Auth Type** | `Bearer Token` |
| **Token** | Your `N8N_MCP_TOKEN` value |

4. Click **"Test Connection"** — you should see a list of available tools
5. Click **"Save"**

### 3. Verify Tools Are Available

After connecting, OpenClaw should show these tools in the tool panel:
- `ingest_video`
- `get_summary`
- `analyze_frames`
- `search_videos`
- `get_raw_transcript`
- `list_videos`
- `compare_videos`

### 4. Test with a Simple Query

In OpenClaw, send a message like:

> "Use the ingest_video tool to process this video: https://www.youtube.com/watch?v=dQw4w9WgXcQ"

Expected response: JSON with `video_id`, `title`, and `status: "raw_ready"`.

## Troubleshooting

**"Connection refused"**
→ Ensure n8n is running and the workflow is **active** (green toggle in n8n)

**"401 Unauthorized"**
→ Check that the Bearer token matches `N8N_MCP_TOKEN` in your `.env`

**"Tool not found"**
→ Ensure both workflows are imported AND activated in n8n

**"Timeout"**
→ Ingestion of long videos can take 2-5 minutes. Increase connector timeout if possible.

## Using Gemini with OpenClaw + youtube-agent

OpenRouter is already configured in `openclaw.json`. Gemini models are available via that provider — no separate Google API key needed.

Models added to `openrouter` provider:
- `google/gemini-2.5-flash-preview` — 1M context, multimodal (text + image), fast
- `google/gemini-2.5-pro-preview` — 1M context, multimodal, reasoning, best quality

To use Gemini as your active model in OpenClaw:
```
/model openrouter/google/gemini-2.5-flash-preview
```

Gemini can then call all 7 youtube-agent MCP tools exactly like any other model.

## Security Note

The MCP token grants full access to all pipeline tools including shell command
execution via yt-dlp/ffmpeg. Keep `N8N_MCP_TOKEN` secret and rotate it if exposed.
