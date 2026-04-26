# Architecture — youtube-ai-agent

## System Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                        AI AGENTS (consumers)                         │
│                                                                       │
│  ┌─────────────────────────┐    ┌──────────────────────────────────┐ │
│  │     Claude Code CLI      │    │           OpenClaw               │ │
│  │   Project: .mcp.json     │    │   MCP Connector → VPS URL       │ │
│  │   transport: streamable  │    │   transport: streamable-http     │ │
│  └────────────┬────────────┘    └─────────────────┬────────────────┘ │
└───────────────┼──────────────────────────────────┼──────────────────┘
                │                                  │
                │    MCP Streamable HTTP            │
                └──────────────┬───────────────────┘
                               │ Bearer Token Auth
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│              n8n (VPS :5678) — MCP Server Endpoint                   │
│              URL: /mcp/youtube-agent                                  │
│                                                                       │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │              youtube_ingestion.json (Layer 1)                    │ │
│  │                                                                   │ │
│  │  MCP Trigger: ingest_video(url)                                  │ │
│  │       │                                                           │ │
│  │       ▼                                                           │ │
│  │  [Validate Input] → [Check Existing?]                            │ │
│  │       │                    │ already ingested → return cached    │ │
│  │       ▼ new video          │                                      │ │
│  │  [Get Metadata]            │                                      │ │
│  │  yt-dlp -j --skip-download │                                      │ │
│  │       │                                                           │ │
│  │       ▼                                                           │ │
│  │  [Download Audio MP3]                                             │ │
│  │  yt-dlp -x --audio-format mp3                                    │ │
│  │       │                                                           │ │
│  │       ▼                                                           │ │
│  │  [Try Subtitles]                                                  │ │
│  │  yt-dlp --write-subs --write-auto-subs                           │ │
│  │       │                                                           │ │
│  │       ▼                                                           │ │
│  │  [Subs Found?] ──YES──→ [Read VTT] → [Clean Text]               │ │
│  │       │                                                           │ │
│  │       NO                                                          │ │
│  │       ▼                                                           │ │
│  │  [Whisper API]  ← Groq /audio/transcriptions                     │ │
│  │  whisper-large-v3                                                 │ │
│  │  (auto-split if MP3 > 25MB)                                      │ │
│  │       │                                                           │ │
│  │       ▼ (both paths merge here)                                  │ │
│  │  [Merge Transcript]                                               │ │
│  │       │                                                           │ │
│  │       ▼                                                           │ │
│  │  [Prepare Summary]                                                │ │
│  │  chunk if > 16K chars                                             │ │
│  │       │                                                           │ │
│  │       ▼                                                           │ │
│  │  [Groq LLaMA 3.3 70B]  ← auto global summary                    │ │
│  │       │                                                           │ │
│  │       ▼                                                           │ │
│  │  [PostgreSQL INSERT]                                              │ │
│  │  youtube_videos + youtube_analyses(global)                       │ │
│  │       │                                                           │ │
│  │       ▼                                                           │ │
│  │  [Return JSON Response]                                           │ │
│  └─────────────────────────────────────────────────────────────────┘ │
│                                                                       │
│  ┌─────────────────────────────────────────────────────────────────┐ │
│  │              youtube_analysis.json (Layer 2)                     │ │
│  │                                                                   │ │
│  │  6 MCP Tools dispatched via Switch:                              │ │
│  │                                                                   │ │
│  │  get_summary(video_id, type)                                     │ │
│  │    ├─ Check cache (PostgreSQL)                                   │ │
│  │    ├─ Cache HIT → return immediately                             │ │
│  │    └─ Cache MISS → Fetch transcript → Chunk → Groq LLaMA         │ │
│  │       → Map-reduce if > 3 chunks → Store → Return                │ │
│  │                                                                   │ │
│  │  analyze_frames(video_id)                                        │ │
│  │    ├─ Check cache                                                 │ │
│  │    ├─ Download video (yt-dlp best[720p])                         │ │
│  │    ├─ Extract frames (ffmpeg, 1/2min, max 60)                   │ │
│  │    ├─ Claude claude-sonnet-4-6 Vision (base64 per frame)                 │ │
│  │    └─ Aggregate timeline → Store → Return                        │ │
│  │                                                                   │ │
│  │  search_videos(query)                                            │ │
│  │    └─ PostgreSQL GIN full-text search → Return snippets          │ │
│  │                                                                   │ │
│  │  get_raw_transcript(video_id)                                    │ │
│  │    └─ PostgreSQL SELECT → Token guard (20K cap) → Return         │ │
│  │                                                                   │ │
│  │  list_videos(limit, offset)                                      │ │
│  │    └─ PostgreSQL paginated SELECT → Return                       │ │
│  │                                                                   │ │
│  │  compare_videos(video_ids, question)                             │ │
│  │    ├─ Fetch global summaries from cache                          │ │
│  │    └─ Groq LLaMA comparative synthesis → Return                  │ │
│  └─────────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│                    PostgreSQL Database                                │
│                                                                       │
│  youtube_videos                  youtube_analyses                    │
│  ───────────────                 ────────────────                    │
│  id (SERIAL PK)                  id (SERIAL PK)                      │
│  video_id (UNIQUE)               video_id (FK)                       │
│  url                             output_type (global/detailed/       │
│  title                                        book/frames)           │
│  duration                        content (TEXT)                      │
│  uploader                        model_used                          │
│  transcript_raw (TEXT)           tokens_used                         │
│  frames_dir                      created_at                          │
│  status                                                               │
│  created_at / updated_at                                              │
│                                                                       │
│  Indexes:                                                             │
│  - GIN on (transcript_raw || title) for full-text search             │
│  - (video_id, output_type) on analyses for cache lookup              │
│  - status on videos for filtering                                     │
└──────────────────────────────────────────────────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────────────────┐
│                    File System (VPS)                                  │
│                                                                       │
│  /data/youtube/                                                       │
│  ├── audio/                                                           │
│  │   ├── {video_id}.mp3          ← downloaded audio                 │
│  │   └── {video_id}_part*.mp3    ← split segments (long videos)     │
│  ├── subs/                                                            │
│  │   └── {video_id}.en.vtt       ← YouTube subtitles (if available) │
│  └── frames/                                                          │
│      └── {video_id}/                                                  │
│          ├── frame_0001.jpg      ← extracted at ~2min intervals      │
│          └── frame_NNNN.jpg      ← max 60 frames per video           │
└──────────────────────────────────────────────────────────────────────┘
                               │
                    ┌──────────┴──────────┐
                    ▼                     ▼
┌──────────────────────────┐ ┌──────────────────────────────────────┐
│     Groq API             │ │         Anthropic API                 │
│                          │ │                                       │
│  Whisper large-v3        │ │  claude-sonnet-4-6                           │
│  - Audio transcription   │ │  - Vision (frame analysis only)      │
│  - 25MB file limit       │ │  - Base64 image input                │
│  - Free tier: 7K tok/min │ │  - ~$0.003/frame                     │
│                          │ │                                       │
│  LLaMA 3.3 70B           │ │  Usage: analyze_frames tool only     │
│  - Text summarization    │ │         Use sparingly                 │
│  - All summary types     │ └──────────────────────────────────────┘
│  - Free tier: 30 req/min │
└──────────────────────────┘
```

## Data Flow Summary

```
YouTube URL
    │
    ▼ ingest_video (Layer 1)
[yt-dlp] → metadata (title, duration, uploader, id)
         → audio MP3
         → subtitles (optional)
    │
    ▼
[Whisper OR subtitle parse] → transcript_raw
    │
    ▼
[Groq LLaMA] → global_summary (auto)
    │
    ▼
[PostgreSQL] stores everything
    │
    ▼ Analysis tools (Layer 2, on-demand)
get_summary    → Groq LLaMA (cached)
analyze_frames → Claude Vision (cached)
search_videos  → PG full-text search
compare_videos → Groq LLaMA synthesis
```

## Security Considerations

- All tool calls require Bearer token authentication
- API keys stored in environment variables (never in code)
- Shell commands use quoted paths to prevent injection
- PostgreSQL queries use dollar-quoting for transcript content
- MCP token should be rotated if exposed

## Performance Characteristics

| Operation | Typical Duration | Notes |
|-----------|-----------------|-------|
| `ingest_video` (with subs) | 30-90s | yt-dlp + summary |
| `ingest_video` (Whisper) | 2-5 min | Depends on video length |
| `get_summary` (cached) | < 1s | PostgreSQL lookup |
| `get_summary` (new) | 10-30s | Groq API call |
| `analyze_frames` | 5-15 min | Claude Vision per frame |
| `search_videos` | < 1s | GIN index |
