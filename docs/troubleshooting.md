# Troubleshooting Guide — youtube-ai-agent

## Common Issues

---

### yt-dlp Errors

#### "Sign in to confirm you're not a bot"
YouTube anti-bot protection. Solutions:

```bash
# Update yt-dlp (most common fix):
sudo yt-dlp -U
# or:
sudo curl -sSL https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp

# If still failing, try with cookies (export from browser):
yt-dlp --cookies-from-browser chrome "YOUR_URL"
# or:
yt-dlp --cookies /path/to/cookies.txt "YOUR_URL"
```

#### "ERROR: Unable to download webpage"
```bash
# Check network connectivity from VPS:
curl -s https://www.youtube.com > /dev/null && echo "YouTube reachable"

# Check if IP is blocked (common with VPS IPs):
# Use a residential proxy or VPN as last resort
```

#### "Requested format not available"
```bash
# List available formats:
yt-dlp -F "https://youtube.com/watch?v=VIDEO_ID"

# The workflow uses: -f 'bestvideo[height<=720][ext=mp4]/best[height<=720]'
# If no 720p: adjust to 480p in the workflow node
```

#### "File too large" during download
Check `MAX_VIDEO_DURATION_SECONDS` in `.env`. Default is 7200 (2 hours).
The metadata check node will reject videos exceeding this limit.

---

### Groq API Errors

#### "Rate limit exceeded"
```
Error: 429 Too Many Requests
```
- Free tier: 30 requests/minute, 7000 tokens/minute for Whisper
- The workflow includes retry logic (3 attempts, 2-3s backoff)
- For heavy usage, consider Groq's paid tier or add delays between calls
- Workaround: Use YouTube subtitles when available (no Whisper call needed)

#### "File size too large for Whisper"
```
Error: 413 Payload Too Large
```
The workflow auto-splits audio > 25MB into 20-minute segments.
If this fails:
```bash
# Manual split test:
ffmpeg -i /data/youtube/audio/VIDEO_ID.mp3 \
  -f segment -segment_time 1200 -c copy \
  /data/youtube/audio/VIDEO_ID_part%03d.mp3
```

#### "Authentication failed"
```
Error: 401 Unauthorized
```
Check `GROQ_API_KEY` is correctly set in n8n environment:
```bash
# In n8n Code node, test:
return [{ json: { key_set: !!process.env.GROQ_API_KEY, prefix: (process.env.GROQ_API_KEY || '').substring(0,8) } }]
```

#### "Model not found"
Groq model names change. Verify current model names at [console.groq.com](https://console.groq.com).
Update `llama-3.3-70b-versatile` and `whisper-large-v3` in workflow nodes if needed.

---

### Anthropic / Claude Vision Errors

#### "Invalid API key"
```bash
# Test Anthropic key:
curl -s -X POST https://api.anthropic.com/v1/messages \
  -H "x-api-key: $ANTHROPIC_API_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "content-type: application/json" \
  -d '{"model":"claude-haiku-4-5-20251001","max_tokens":5,"messages":[{"role":"user","content":"Hi"}]}' | jq .
```

#### "Frame file not found" during analyze_frames
The video download step may have failed. Check:
```bash
ls -la /data/youtube/audio/VIDEO_ID_video.mp4
# If missing, yt-dlp failed. Check n8n execution logs.
```

#### High cost warning
`analyze_frames` costs ~$0.003-0.005 per frame. 60 frames = ~$0.18-0.30.
To reduce cost, modify the ffmpeg interval in the workflow (change `120` to `300` for 1 frame/5min).

---

### PostgreSQL Errors

#### "Connection refused"
```bash
pg_isready -h localhost -p 5432
sudo systemctl status postgresql
sudo systemctl start postgresql
```

#### "Permission denied for table"
```bash
# Grant permissions:
psql -U postgres -c "GRANT ALL PRIVILEGES ON DATABASE youtube_agent TO your_user;"
psql -U postgres -d youtube_agent -c "GRANT ALL ON ALL TABLES IN SCHEMA public TO your_user;"
psql -U postgres -d youtube_agent -c "GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO your_user;"
```

#### "Table does not exist"
Schema wasn't applied. Run:
```bash
psql -U your_user -d youtube_agent -f database/schema.sql
```

#### "ERROR: syntax error" in INSERT with dollar-quoting
This happens if your PostgreSQL version < 9.0 (very unlikely).
Check: `psql --version`. Must be 9.0+.

---

### n8n Errors

#### Workflow execution timeout
Long videos (2h) can take 5+ minutes to transcribe.
Increase timeout in n8n settings:
```ini
# In /etc/systemd/system/n8n.service:
Environment=EXECUTIONS_TIMEOUT=600000
```

#### "Cannot read properties of undefined (reading 'json')"
This usually means a previous node returned no data.
Check n8n execution logs → find which node returned empty.

Common cause: PostgreSQL returned 0 rows → check the query and credentials.

#### MCP endpoint returns 404 after activation
- Ensure `WEBHOOK_URL` is set correctly in n8n environment
- The webhookId must be `youtube-agent` (check MCP Trigger node settings)
- Try deactivating and reactivating the workflow

#### "Cannot connect to MCP server"
From Claude Code side:
```bash
# Test connectivity manually:
curl -v -H "Authorization: Bearer $N8N_MCP_TOKEN" \
  "${N8N_VPS_URL}/mcp/youtube-agent"
```

---

### Storage Issues

#### Disk space on /data/youtube
```bash
du -sh /data/youtube/*
# MP3 files: ~1MB/minute of audio
# Frames: ~50-200KB per .jpg
# A 2-hour video: ~120MB audio + ~6MB frames

# Clean up audio after transcription (transcript is in DB):
find /data/youtube/audio -name "*.mp3" -mtime +7 -delete

# Check available space:
df -h /data/youtube
```

#### Permission denied writing to /data/youtube
```bash
# Check owner:
ls -la /data/youtube

# Fix for n8n user:
sudo chown -R n8n:n8n /data/youtube
# Or for current user:
sudo chown -R $(whoami):$(whoami) /data/youtube
sudo chmod -R 755 /data/youtube
```

---

### VTT Subtitle Parsing Issues

#### Empty transcript from subtitles
VTT files contain formatting tags that need stripping. The workflow uses `sed` for this.
Check if the VTT file is valid:
```bash
cat /data/youtube/subs/VIDEO_ID.en.vtt | head -30
```

If the file is empty or malformed, force Whisper by temporarily renaming:
```bash
mv /data/youtube/subs/VIDEO_ID.en.vtt /data/youtube/subs/VIDEO_ID.en.vtt.bak
# Re-run ingest_video — will use Whisper instead
```

---

### Debugging Tips

#### Enable verbose n8n execution logs:
```ini
Environment=N8N_LOG_LEVEL=debug
Environment=N8N_LOG_OUTPUT=console,file
```

#### Test individual workflow nodes:
1. Open workflow in n8n editor
2. Click a specific node
3. Click "Test node" to run it with sample input

#### Check what's in the database:
```sql
-- Recent videos:
SELECT video_id, title, status, created_at, length(transcript_raw) as transcript_len
FROM youtube_videos ORDER BY created_at DESC LIMIT 10;

-- Analyses available:
SELECT video_id, output_type, length(content) as content_len, created_at
FROM youtube_analyses ORDER BY created_at DESC LIMIT 20;

-- Re-run ingestion for a failed video:
UPDATE youtube_videos SET status = 'pending' WHERE video_id = 'YOUR_ID';
DELETE FROM youtube_analyses WHERE video_id = 'YOUR_ID';
```
