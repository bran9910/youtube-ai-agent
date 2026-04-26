# n8n Setup Guide — youtube-ai-agent

## Installing n8n (Native, No Docker)

If n8n is not yet installed:

```bash
# Install Node.js 20+
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt-get install -y nodejs

# Install n8n globally
sudo npm install -g n8n

# Verify
n8n --version
```

### Running n8n as a systemd service

Create `/etc/systemd/system/n8n.service`:

```ini
[Unit]
Description=n8n Workflow Automation
After=network.target

[Service]
Type=simple
User=n8n
Environment=N8N_PORT=5678
Environment=N8N_PROTOCOL=https
Environment=N8N_HOST=your-vps-domain.com
Environment=WEBHOOK_URL=https://your-vps-domain.com:5678/
Environment=GROQ_API_KEY=your_groq_key_here
Environment=ANTHROPIC_API_KEY=your_anthropic_key_here
Environment=DATA_DIR=/data/youtube
Environment=MAX_VIDEO_DURATION_SECONDS=7200
ExecStart=/usr/bin/n8n start
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo useradd -r -s /bin/false n8n 2>/dev/null || true
sudo mkdir -p /home/n8n && sudo chown n8n:n8n /home/n8n
sudo systemctl daemon-reload
sudo systemctl enable n8n
sudo systemctl start n8n
sudo systemctl status n8n
```

---

## Importing Workflows

### Method 1: n8n UI
1. Open `https://your-vps.com:5678`
2. Click **"+"** (new workflow)
3. Menu (⋮) → **"Import from file"**
4. Select `n8n/workflows/youtube_ingestion.json`
5. Click **"Save"** (Ctrl+S)
6. Repeat for `youtube_analysis.json`

### Method 2: n8n CLI
```bash
n8n import:workflow --input=n8n/workflows/youtube_ingestion.json
n8n import:workflow --input=n8n/workflows/youtube_analysis.json
```

---

## Configuring PostgreSQL Credentials

1. In n8n UI: **Settings** (gear icon) → **Credentials**
2. Click **"Add credential"**
3. Search for **"Postgres"**
4. Fill in:
   - **Name**: `PostgreSQL` (must match exactly)
   - **Host**: your PostgreSQL host (e.g., `localhost`)
   - **Port**: `5432`
   - **Database**: `youtube_agent`
   - **User**: your DB user
   - **Password**: your DB password
   - **SSL**: disabled for local PostgreSQL
5. Click **"Save"**

> The credential name `PostgreSQL` is referenced directly in the workflow nodes.
> If you use a different name, update it in each Postgres node.

---

## Configuring API Keys in n8n Environment

The workflows access Groq and Anthropic keys via `$env.GROQ_API_KEY` and
`$env.ANTHROPIC_API_KEY`. These must be set in the n8n **process environment**.

### For systemd service:
Edit `/etc/systemd/system/n8n.service` and add:
```ini
Environment=GROQ_API_KEY=gsk_your_key_here
Environment=ANTHROPIC_API_KEY=sk-ant-your_key_here
Environment=DATA_DIR=/data/youtube
```

Then reload:
```bash
sudo systemctl daemon-reload
sudo systemctl restart n8n
```

### Verify env vars are accessible in n8n:
In a Code node (test), run:
```javascript
return [{ json: { groq: !!process.env.GROQ_API_KEY } }];
```
Should return `{ groq: true }`.

---

## Activating Workflows

1. Open each workflow in n8n editor
2. Toggle the **Active** switch in the top-right corner
3. Status should show green "Active"

Both workflows must be active for all MCP tools to be available.

---

## Configuring MCP Server Trigger Auth (Optional but Recommended)

In the MCP Server Trigger node of each workflow:

1. Click the **MCP Server Trigger** node
2. In **Authentication**, select **"Header Auth"**
3. Set header name: `Authorization`
4. Set value: `Bearer YOUR_N8N_MCP_TOKEN`

This ensures only requests with the correct token can trigger your workflows.

---

## n8n Configuration Tips for This Project

### Increase execution timeout:
For long video transcriptions (Whisper on 2h videos), increase the default 5min timeout:

In n8n Settings → `N8N_EXECUTIONS_TIMEOUT=600` (seconds) or via env var:
```ini
Environment=EXECUTIONS_TIMEOUT=600000
```

### Enable workflow history:
Useful for debugging:
```ini
Environment=EXECUTIONS_DATA_SAVE_ON_SUCCESS=all
Environment=EXECUTIONS_DATA_SAVE_ON_ERROR=all
```

### Set webhook URL correctly:
```ini
Environment=WEBHOOK_URL=https://your-vps-domain.com:5678/
```
This is required for n8n to generate correct webhook/MCP URLs.

---

## Verifying Everything Works

```bash
# Check n8n is running
curl -s http://localhost:5678/healthz

# Check PostgreSQL has data (after first ingestion)
psql -U your_user -d youtube_agent -c "SELECT video_id, title, status FROM youtube_videos LIMIT 5;"

# Run the full test suite
./scripts/test_pipeline.sh
```
