# n8n Workflows — Setup Guide

## Importing Workflows

### Step 1: Open n8n
Navigate to your n8n instance: `http://your-vps:5678`

### Step 2: Import youtube_ingestion.json
1. Click the **"+"** button to create a new workflow
2. Click the **three dots menu** (⋮) in the top-right corner
3. Select **"Import from file"**
4. Choose `n8n/workflows/youtube_ingestion.json`
5. Click **"Save"**

### Step 3: Import youtube_analysis.json
Repeat the same process for `n8n/workflows/youtube_analysis.json`.

---

## Configuring Credentials

Before activating workflows, create three credential sets in n8n:

### PostgreSQL Credential
1. Go to **Settings → Credentials → Add Credential**
2. Select **"Postgres"**
3. Name it exactly: `PostgreSQL`
4. Fill in your database details from `.env`:
   - Host: `POSTGRES_HOST`
   - Port: `POSTGRES_PORT`
   - Database: `POSTGRES_DB`
   - User: `POSTGRES_USER`
   - Password: `POSTGRES_PASSWORD`

### Note on Groq and Anthropic API Keys
> **n8n 2.x limitation:** `process.env` and `$env` are not accessible inside Code nodes even with `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`. API keys must be hardcoded directly in the workflow Code nodes. Set them via `scripts/create_mcp_workflows.py` or update them in the n8n workflow editor after import.

---

## Activating Workflows

1. Open each workflow in the editor
2. Click the **toggle switch** in the top-right corner to set it to **Active**
3. The workflow is now listening for MCP connections

---

## Getting the MCP Endpoint URL

After activating `youtube_ingestion.json`:

1. Click on the **MCP Server Trigger** node
2. In the right panel, copy the **Production URL**

The URL format will be:
```
https://your-vps.com:5678/mcp/youtube-agent
```

> **Important**: Both workflows share the same `webhookId: "youtube-agent"`,
> so they expose all tools under a single MCP endpoint URL.
> Use this single URL in both `.mcp.json` and OpenClaw.

---

## Testing Workflows Manually

You can test directly in n8n without MCP:

1. Open the `youtube_ingestion` workflow
2. Click **"Test workflow"** (or press Ctrl+Enter)
3. In the MCP Trigger node, set test data:
   ```json
   { "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ" }
   ```
4. Click **"Execute node"**

---

## Troubleshooting

**"yt-dlp: command not found"**
→ Run `scripts/install_dependencies.sh` on the VPS, or install manually:
```bash
pip install yt-dlp
# or
curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp
chmod +x /usr/local/bin/yt-dlp
```

**"Permission denied: /data/youtube"**
→ Run: `sudo chown -R $(whoami):$(whoami) /data/youtube`
→ Or ensure n8n runs as a user with write access to `/data/youtube`

**"PostgreSQL connection failed"**
→ Verify credentials, check PostgreSQL is running: `pg_isready`

**Workflow executes but no data in database**
→ Check n8n execution logs for the Postgres node errors
→ Ensure schema was applied: `psql -d youtube_agent -c '\dt'`

> **Note:** The YouTube data (`youtube_videos`, `youtube_analyses`) lives in the **`youtube_agent`** database, not `n8n`. To inspect:
> ```bash
> docker exec n8n-postgres psql -U n8n -d youtube_agent -c "SELECT video_id, title FROM youtube_videos;"
> ```

**"The workflow did not return a response"** from a sub-workflow
→ A Merge node with `chooseBranch: waitForBoth` is blocking. Only one branch of an IF executes; the Merge never receives input from the other branch and hangs. Fix: remove the Merge node entirely — let `Return Cached X` and `Format X Result` both be terminal output nodes.

**`compare_videos` crashes or returns empty result**
→ The `Parse Input` node must produce `video_ids` (array) and `question`. YouTube IDs are 11-char strings matching `[a-zA-Z0-9_-]{11}` — extract them via regex. Detect `question:` keyword for the question. Without this, the SQL `$json.video_ids.join(...)` throws on `undefined`.

**`analyze_frames` returns `frame_count: 0`**
→ Three causes to check in order:
1. No video file — `ingest_video` only saves `audio.mp3`. `Extract Frames` must call yt-dlp to download the video if no `.mp4`/`.webm`/`.mkv` exists in the video directory.
2. Shell variable in JS template — `${INTERVAL}` in a JS template literal is JS interpolation, not shell. Compute the value in JS first: `const interval = Math.max(10, Math.floor(duration / 30))`.
3. Stale empty cache — delete it: `DELETE FROM youtube_analyses WHERE video_id='...' AND output_type='frames';`
