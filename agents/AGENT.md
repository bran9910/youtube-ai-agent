# AGENT.md — youtube-ai-agent

## What This Project Does

`youtube-ai-agent` is an automated YouTube video analysis pipeline that you
(Claude Code) can control entirely through MCP tools. It enables you to:

1. **Ingest** any YouTube video: download audio, transcribe it (subtitles or Whisper), and auto-generate a summary
2. **Analyze** videos on-demand: global overview, detailed chapter breakdown, or full book-format article
3. **Search** your library of ingested videos by full-text query
4. **Compare** multiple videos on a specific question
5. **Analyze frames** visually when slide/screen content matters

All data is stored in PostgreSQL. Expensive operations are cached — calling the same tool twice returns the cached result instantly.

---

## MCP Tools Available

See `agents/tools.md` for full input/output specifications.

| Tool | When to use |
|------|-------------|
| `ingest_video` | First step for any new YouTube URL |
| `get_summary` | Get overview or research content (global/detailed/book) |
| `analyze_frames` | Only when visual content matters (slides, code, diagrams) |
| `search_videos` | Find videos already in the library before ingesting |
| `get_raw_transcript` | Only when you need exact quotes — use sparingly |
| `list_videos` | Browse the library with pagination |
| `compare_videos` | Synthesize insights across multiple videos |

---

## Recommended Workflow Patterns

### Pattern 1: Analyze a New Video

```
1. search_videos(query="topic keywords")
   → If found: use existing video_id, skip ingestion
   → If not found: proceed to step 2

2. ingest_video(url="https://youtube.com/watch?v=...")
   → Returns: video_id, title, duration, summary_preview

3. get_summary(video_id, type="global")
   → Quick overview. Decide if deeper analysis is needed.

4. (Optional) get_summary(video_id, type="detailed")
   → Chapter breakdown for research or detailed note-taking

5. (Optional) get_summary(video_id, type="book")
   → Full long-form article for content creation
```

### Pattern 2: Research a Topic Across Multiple Videos

```
1. search_videos(query="your research topic")
   → Get list of relevant video_ids

2. For each relevant video:
   get_summary(video_id, type="detailed")

3. compare_videos(video_ids=[...], question="your specific question")
   → Synthesized comparison

4. (Optional) get_raw_transcript(video_id)
   → Only for exact quotes or deep fact-checking
```

### Pattern 3: Content Creation from Video

```
1. ingest_video(url) → video_id
2. get_summary(video_id, type="book")
   → Full structured article ready for editing
3. (Optional) analyze_frames(video_id)
   → Add visual context if video has slides/diagrams
```

### Pattern 4: Visual Content Analysis

```
1. ingest_video(url) → video_id
2. analyze_frames(video_id)
   → Frame-by-frame visual timeline
3. get_summary(video_id, type="detailed")
   → Combine audio + visual insights
```

---

## Token Management Rules

**CRITICAL: Protect your context window.**

- Never call `get_raw_transcript` unless you specifically need exact verbatim quotes
- A 2-hour video transcript ≈ 30,000-50,000 tokens — this will overflow your context
- Always start with `get_summary(type="global")` (≈400 tokens) before going deeper
- The `book` summary type can be 3,000-4,000 tokens for long videos
- `analyze_frames` returns at most 4,000 tokens regardless of frame count
- If you need specific information from a transcript, use `search_videos` first

**Token cost estimates per operation:**
| Operation | Approx. tokens consumed |
|-----------|------------------------|
| `get_summary` (global) | ~400 |
| `get_summary` (detailed) | ~1,500 |
| `get_summary` (book) | ~3,500 |
| `analyze_frames` | ~2,000-4,000 |
| `get_raw_transcript` (short video) | ~5,000-15,000 |
| `get_raw_transcript` (long video) | Up to 20,000 (capped) |

---

## Chaining Tools for Complex Tasks

### "Compare 3 videos explaining X"
```
search_videos("X") → find existing videos
ingest_video(url1), ingest_video(url2), ingest_video(url3)  [if needed]
compare_videos([id1, id2, id3], "How do they explain X differently?")
```

### "Create a study guide from a lecture series"
```
For each lecture URL:
  ingest_video(url) → id
  get_summary(id, "detailed") → store chapter breakdowns
Synthesize manually from the detailed summaries
```

### "Find what a speaker said about a topic"
```
search_videos("speaker name topic") → find video_id
get_summary(video_id, "detailed") → find the relevant section
If exact quote needed: get_raw_transcript(video_id)
```

### "Analyze a tutorial video with code"
```
ingest_video(url) → id
analyze_frames(id) → extract code shown on screen
get_summary(id, "detailed") → understand the teaching flow
Combine frame text_on_screen + summary for complete picture
```

---

## Important Constraints

- **Storage**: Audio files live in `/data/youtube/audio/`. Clean up periodically.
- **Duration limit**: Videos > 2 hours are rejected by default (configurable).
- **Frame analysis cost**: Max 60 frames per video (~$0.18 in Claude API credits). Only use when visual content adds value.
- **Groq rate limits**: Free tier = 30 requests/min. If you hit rate limits, wait 60 seconds and retry.
- **Language**: All prompts are in English. Transcripts in other languages will be summarized in English.

---

## Error Handling

| Error | Meaning | Action |
|-------|---------|--------|
| `status: "error"` in ingest | yt-dlp failed | Check URL validity, try again |
| `"no transcript available"` | Video has no audio/subs | Cannot process this video |
| `"video already ingested"` | Duplicate | Use returned video_id directly |
| `"rate_limit"` | Groq API limit | Wait 60s, retry |
| `"transcript_truncated"` | > 20K tokens | Use summaries instead |
| `"frames_not_available"` | Video-only, no download | Run ingest_video first |

---

## System Architecture

- **MCP Endpoint**: `${N8N_VPS_URL}/mcp/youtube-agent` (Streamable HTTP)
- **Database**: PostgreSQL — `youtube_videos` + `youtube_analyses` tables
- **Storage**: `/data/youtube/{audio,subs,frames}/`
- **Transcription**: YouTube subtitles (primary) → Groq Whisper (fallback)
- **Analysis**: Groq LLaMA 3.3 70B (text) + Vision fallback chain: Groq llama-4-scout → Gemini 1.5 Flash → Anthropic Haiku
