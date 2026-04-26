# MCP Tools Reference — youtube-ai-agent

All tools are exposed via the n8n MCP Server Trigger endpoint.
Maximum response size: **4000 tokens**. Longer outputs are truncated with a warning.

---

## Tool 1: `ingest_video`

**Workflow**: `youtube_ingestion.json`
**Purpose**: Download, transcribe, and store a YouTube video for analysis.

### Input
```json
{
  "url": "https://www.youtube.com/watch?v=VIDEO_ID"
}
```

### Process
1. Downloads audio as MP3 via yt-dlp
2. Attempts to fetch YouTube subtitles (free, instant)
3. Falls back to Groq Whisper large-v3 transcription if no subtitles
4. Auto-generates a global summary via Groq LLaMA 3.3 70B
5. Stores everything in PostgreSQL

### Output
```json
{
  "video_id": "abc123",
  "title": "Video Title",
  "duration": 3642,
  "uploader": "Channel Name",
  "status": "raw_ready",
  "transcript_source": "subtitles | whisper",
  "summary_preview": "First 200 chars of the auto-generated summary...",
  "message": "Ingestion complete. Use video_id for further analysis."
}
```

### Notes
- Idempotent: re-ingesting an existing video_id returns cached result
- Videos > 2 hours are rejected (configurable via MAX_VIDEO_DURATION_SECONDS)
- Audio files are retained for potential re-transcription

---

## Tool 2: `get_summary`

**Workflow**: `youtube_analysis.json`
**Purpose**: Generate or retrieve a summary of a previously ingested video.

### Input
```json
{
  "video_id": "abc123",
  "type": "global" | "detailed" | "book"
}
```

### Summary Types
| Type | Output | Best for |
|------|--------|----------|
| `global` | ~300-word prose summary | Quick overview, sharing |
| `detailed` | Chapter breakdown + key points | Research, studying |
| `book` | Full long-form article/chapter | Content creation |

### Output
```json
{
  "video_id": "abc123",
  "type": "global",
  "content": "... markdown content ...",
  "cached": true,
  "model_used": "llama-3.3-70b-versatile",
  "tokens_used": 450
}
```

### Notes
- Results are cached in PostgreSQL — subsequent calls are instant
- If transcript > 20K tokens, map-reduce chunking is applied automatically
- `book` type may approach the 4000-token response limit for long videos

---

## Tool 3: `analyze_frames`

**Workflow**: `youtube_analysis.json`
**Purpose**: Extract and analyze video frames using vision AI (Groq → Gemini → Anthropic fallback).

### Input
```json
{
  "video_id": "abc123"
}
```

### Process
1. Downloads video (if not already downloaded)
2. Extracts 1 frame every 2 minutes via ffmpeg (max 60 frames)
3. Analyzes each frame with vision AI using priority fallback:
   - **Primary**: Groq (`meta-llama/llama-4-scout-17b-16e-instruct`) — uses existing `GROQ_API_KEY`
   - **Fallback 1**: Google Gemini (`gemini-1.5-flash`) — free tier via `GEMINI_API_KEY`
   - **Fallback 2**: Anthropic (`claude-haiku-4-5-20251001`) — optional via `ANTHROPIC_API_KEY`
4. Aggregates into a visual timeline
5. Stores in `youtube_analyses` with `output_type='frames'`

### Output
```json
{
  "video_id": "abc123",
  "total_frames": 24,
  "frames_analyzed": 24,
  "model_used": "llama-4-scout-17b",
  "timeline": [
    {
      "timestamp": "00:02:00",
      "scene_type": "presentation_slide",
      "text_on_screen": "Introduction to Neural Networks",
      "key_information": "Speaker introduces the 3-layer architecture concept",
      "continuity": "new_topic"
    }
  ],
  "cached": false
}
```

### Cost & Provider Notes
- **Groq** (primary): Free tier, no extra cost beyond existing GROQ_API_KEY usage
- **Gemini** (fallback): Free tier at aistudio.google.com — 1500 req/day, generous limits
- **Anthropic** (last resort): ~$0.00025/frame with claude-haiku. 60 frames ≈ $0.015
- Use only when visual content is essential (slides, diagrams, code on screen)
- Audio-only or talking-head videos do not benefit from frame analysis

---

## Tool 4: `search_videos`

**Workflow**: `youtube_analysis.json`
**Purpose**: Full-text search across all ingested video transcripts and titles.

### Input
```json
{
  "query": "machine learning gradient descent"
}
```

### Output
```json
{
  "query": "machine learning gradient descent",
  "results": [
    {
      "video_id": "abc123",
      "title": "Deep Learning from Scratch",
      "uploader": "AI Channel",
      "relevance_score": 0.87,
      "snippet": "...the gradient descent algorithm updates weights by computing the partial derivative...",
      "duration": 2340,
      "status": "raw_ready"
    }
  ],
  "total": 3
}
```

### Notes
- Uses PostgreSQL GIN index for fast full-text search (English stemming)
- Returns up to 10 results sorted by relevance
- Always call this before `ingest_video` to avoid re-ingesting known content

---

## Tool 5: `get_raw_transcript`

**Workflow**: `youtube_analysis.json`
**Purpose**: Retrieve the full raw transcript of a video.

### Input
```json
{
  "video_id": "abc123"
}
```

### Output
```json
{
  "video_id": "abc123",
  "title": "Video Title",
  "transcript": "Full transcript text...",
  "estimated_tokens": 8500,
  "warning": null
}
```

### Warning
- If `estimated_tokens > 20000`, the response includes a warning and the transcript is truncated to the first 20K tokens
- **Use sparingly** — raw transcripts consume large amounts of context window
- Prefer `get_summary` for most use cases

---

## Tool 6: `list_videos`

**Workflow**: `youtube_analysis.json`
**Purpose**: List all ingested videos with pagination.

### Input
```json
{
  "limit": 20,
  "offset": 0
}
```

### Output
```json
{
  "videos": [
    {
      "video_id": "abc123",
      "title": "Video Title",
      "uploader": "Channel Name",
      "duration": 3642,
      "status": "raw_ready",
      "created_at": "2024-01-15T10:30:00Z"
    }
  ],
  "total": 47,
  "limit": 20,
  "offset": 0
}
```

---

## Tool 7: `compare_videos`

**Workflow**: `youtube_analysis.json`
**Purpose**: Compare multiple videos on a specific question or topic.

### Input
```json
{
  "video_ids": ["abc123", "def456", "ghi789"],
  "question": "What approach does each author recommend for learning programming?"
}
```

### Output
```json
{
  "question": "What approach does each author recommend for learning programming?",
  "comparisons": [
    {
      "video_id": "abc123",
      "title": "Learn Python in 2024",
      "answer": "Emphasizes project-based learning from day one..."
    }
  ],
  "synthesis": "All three authors agree on X, but differ on Y..."
}
```

### Notes
- Requires all video_ids to be already ingested
- Uses global summaries (cached) — does not re-read full transcripts
- Limited to 5 videos per comparison to stay within token limits
