#!/usr/bin/env python3
"""
Creates and imports the YouTube MCP Server workflows into n8n.
Architecture: 1 MCP server workflow + 7 tool sub-workflows (toolWorkflow pattern).
"""
import json
import subprocess
import sys
import time
import uuid

N8N_URL = "http://localhost:5678"
API_KEY = "${N8N_API_KEY}"
PG_CRED_ID = "${PG_CRED_ID}"
BEARER_CRED_ID = None  # will be created or fetched

def api(method, path, data=None):
    cmd = ["curl", "-s", "-X", method,
           f"{N8N_URL}/api/v1{path}",
           "-H", f"X-N8N-API-KEY: {API_KEY}",
           "-H", "Content-Type: application/json"]
    if data:
        cmd += ["-d", json.dumps(data)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except:
        print(f"API error: {r.stdout[:500]}")
        return {}

def get_or_create_bearer_cred():
    """Get existing bearer auth credential or create one."""
    creds = api("GET", "/credentials")
    items = creds.get("data", [])
    for c in items:
        if c.get("type") == "httpBearerAuth":
            print(f"Using existing bearer credential: {c['id']}")
            return c["id"]
    # Create new one
    result = api("POST", "/credentials", {
        "name": "YouTube MCP Bearer",
        "type": "httpBearerAuth",
        "data": {
            "token": "${N8N_MCP_TOKEN}"
        }
    })
    cid = result.get("id")
    print(f"Created bearer credential: {cid}")
    return cid

def node(nid, name, ntype, tv, pos, params, creds=None):
    n = {"id": nid, "name": name, "type": ntype, "typeVersion": tv,
         "position": pos, "parameters": params}
    if creds:
        n["credentials"] = creds
    return n

def make_trigger():
    return node("trigger", "When Executed by Another Workflow",
                "n8n-nodes-base.executeWorkflowTrigger", 1, [0, 0],
                {"inputSource": "passthrough"})

def pg_node(nid, name, pos, query, pg_cred_id):
    return node(nid, name, "n8n-nodes-base.postgres", 2.5, pos,
                {"operation": "executeQuery", "query": query, "options": {}},
                {"postgres": {"id": pg_cred_id, "name": "PostgreSQL"}})

def code_node(nid, name, pos, code):
    return node(nid, name, "n8n-nodes-base.code", 2, pos,
                {"jsCode": code})

def http_node(nid, name, pos, method, url, headers, body):
    return node(nid, name, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": method, "url": url,
        "sendHeaders": True,
        "headerParameters": {"parameters": headers},
        "sendBody": True, "specifyBody": "json",
        "jsonBody": json.dumps(body)
    })

def conn(src, dst, stype="main", dtype="main", sidx=0, didx=0):
    return {"node": dst, "type": dtype, "index": didx}

def build_connections(pairs):
    """pairs: list of (src_name, dst_name, src_output_idx, dst_input_idx)"""
    conns = {}
    for src, dst, *indices in pairs:
        sidx = indices[0] if indices else 0
        didx = indices[1] if len(indices) > 1 else 0
        if src not in conns:
            conns[src] = {"main": [[]]}
        while len(conns[src]["main"]) <= sidx:
            conns[src]["main"].append([])
        conns[src]["main"][sidx].append({"node": dst, "type": "main", "index": didx})
    return conns

# ============================================================
# SUB-WORKFLOW 1: list_videos
# ============================================================
def make_list_videos():
    nodes = [
        make_trigger(),
        pg_node("pg1", "List Videos DB", [200, 0],
                "SELECT video_id, title, uploader, duration, status, created_at\nFROM youtube_videos\nORDER BY created_at DESC\nLIMIT {{ Math.min($('When Executed by Another Workflow').first().json.query.limit || 20, 50) }}\nOFFSET {{ $('When Executed by Another Workflow').first().json.query.offset || 0 }};",
                PG_CRED_ID),
        pg_node("pg2", "Count Total Videos", [400, 0],
                "SELECT count(*)::int as total FROM youtube_videos;",
                PG_CRED_ID),
        code_node("code1", "Format List Response", [600, 0], """
const items = $('List Videos DB').all();
const count = $('Count Total Videos').first().json.total;
const q = $('When Executed by Another Workflow').first().json.query || {};
const videos = items.map(i => ({
  video_id: i.json.video_id,
  title: i.json.title,
  uploader: i.json.uploader,
  duration: i.json.duration,
  status: i.json.status,
  created_at: i.json.created_at
}));
return [{ json: {
  total: count,
  limit: Math.min(q.limit || 20, 50),
  offset: q.offset || 0,
  videos
}}];
""")
    ]
    conns = build_connections([
        ("When Executed by Another Workflow", "List Videos DB"),
        ("List Videos DB", "Count Total Videos"),
        ("Count Total Videos", "Format List Response"),
    ])
    return {"name": "tool_list_videos", "nodes": nodes, "connections": conns, "settings": {}}

# ============================================================
# SUB-WORKFLOW 2: search_videos
# ============================================================
def make_search_videos():
    nodes = [
        make_trigger(),
        pg_node("pg1", "Search Videos DB", [200, 0],
                "SELECT\n  v.video_id, v.title, v.uploader, v.duration, v.status,\n  ts_rank(to_tsvector('english', COALESCE(v.transcript_raw,'') || ' ' || COALESCE(v.title,'')), plainto_tsquery('english', '{{ $('When Executed by Another Workflow').first().json.query.query }}')) as rank\nFROM youtube_videos v\nWHERE to_tsvector('english', COALESCE(v.transcript_raw,'') || ' ' || COALESCE(v.title,'')) @@ plainto_tsquery('english', '{{ $('When Executed by Another Workflow').first().json.query.query }}')\n  OR v.title ILIKE '%{{ $('When Executed by Another Workflow').first().json.query.query }}%'\nORDER BY rank DESC\nLIMIT 10;",
                PG_CRED_ID),
        code_node("code1", "Format Search Results", [400, 0], """
const items = $input.all();
const q = $('When Executed by Another Workflow').first().json.query || {};
const results = items.map(i => ({
  video_id: i.json.video_id,
  title: i.json.title,
  uploader: i.json.uploader,
  duration: i.json.duration,
  status: i.json.status,
  rank: i.json.rank
}));
return [{ json: { query: q.query, count: results.length, results } }];
""")
    ]
    conns = build_connections([
        ("When Executed by Another Workflow", "Search Videos DB"),
        ("Search Videos DB", "Format Search Results"),
    ])
    return {"name": "tool_search_videos", "nodes": nodes, "connections": conns, "settings": {}}

# ============================================================
# SUB-WORKFLOW 3: get_raw_transcript
# ============================================================
def make_get_raw_transcript():
    nodes = [
        make_trigger(),
        pg_node("pg1", "Get Transcript", [200, 0],
                "SELECT video_id, title, transcript_raw, length(transcript_raw) as char_count\nFROM youtube_videos WHERE video_id = '{{ $('When Executed by Another Workflow').first().json.query.video_id }}' LIMIT 1;",
                PG_CRED_ID),
        code_node("code1", "Format Transcript", [400, 0], """
const row = $input.first().json;
const q = $('When Executed by Another Workflow').first().json.query || {};
if (!row.transcript_raw) {
  return [{ json: { error: `Video ${q.video_id} not found or has no transcript. Run ingest_video first.` } }];
}
const charCount = row.char_count || row.transcript_raw.length;
const estimatedTokens = Math.round(charCount / 4);
const TOKEN_LIMIT = 60000;
const transcript = row.transcript_raw.length > TOKEN_LIMIT
  ? row.transcript_raw.substring(0, TOKEN_LIMIT) + '\\n\\n[TRUNCATED - too large]'
  : row.transcript_raw;
return [{ json: {
  video_id: row.video_id,
  title: row.title,
  char_count: charCount,
  estimated_tokens: estimatedTokens,
  truncated: row.transcript_raw.length > TOKEN_LIMIT,
  transcript
}}];
""")
    ]
    conns = build_connections([
        ("When Executed by Another Workflow", "Get Transcript"),
        ("Get Transcript", "Format Transcript"),
    ])
    return {"name": "tool_get_raw_transcript", "nodes": nodes, "connections": conns, "settings": {}}

# ============================================================
# SUB-WORKFLOW 4: get_summary
# ============================================================
def make_get_summary():
    groq_key = "{{ $env.GROQ_API_KEY }}"
    nodes = [
        make_trigger(),
        pg_node("pg_cache", "Check Summary Cache", [200, 0],
                "SELECT a.content, a.model_used, a.tokens_used, v.title\nFROM youtube_analyses a\nJOIN youtube_videos v ON v.video_id = a.video_id\nWHERE a.video_id = '{{ $('When Executed by Another Workflow').first().json.query.video_id }}'\n  AND a.output_type = '{{ $('When Executed by Another Workflow').first().json.query.type || 'global' }}'\nORDER BY a.created_at DESC LIMIT 1;",
                PG_CRED_ID),
        node("if_cache", "Cache Hit?", "n8n-nodes-base.if", 2, [400, 0],
             {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                             "conditions": [{"id": "c1", "leftValue": "={{ $json.content }}", "rightValue": "", "operator": {"type": "string", "operation": "notEmpty"}}],
                             "combinator": "and"},
              "options": {}}),
        code_node("code_cached", "Return Cached Summary", [600, -100], """
const row = $input.first().json;
const q = $('When Executed by Another Workflow').first().json.query || {};
const TOKEN_LIMIT = 16000;
const content = row.content || '';
const truncated = content.length > TOKEN_LIMIT;
return [{ json: {
  video_id: q.video_id,
  type: q.type || 'global',
  title: row.title,
  cached: true,
  content: truncated ? content.substring(0, TOKEN_LIMIT) + '\\n\\n[TRUNCATED]' : content,
  model_used: row.model_used,
  tokens_used: row.tokens_used
}}];
"""),
        pg_node("pg_transcript", "Fetch Transcript", [600, 100],
                "SELECT video_id, title, transcript_raw, duration FROM youtube_videos WHERE video_id = '{{ $('When Executed by Another Workflow').first().json.query.video_id }}' LIMIT 1;",
                PG_CRED_ID),
        code_node("code_prepare", "Prepare Summary Request", [800, 100], """
const row = $input.first().json;
const q = $('When Executed by Another Workflow').first().json.query || {};
if (!row.transcript_raw) {
  throw new Error(`Video ${q.video_id} not found or has no transcript. Run ingest_video first.`);
}
const summaryType = q.type || 'global';
const prompts = {
  global: 'Create a concise summary (~300 words) covering: main topic, key points, conclusions.',
  detailed: 'Create a detailed chapter-by-chapter analysis with timestamps, key insights, and quotes.',
  book: 'Write a comprehensive long-form article based on this transcript as if writing a book chapter.'
};
const prompt = prompts[summaryType] || prompts.global;
const MAX_CHARS = 120000;
const transcript = row.transcript_raw.length > MAX_CHARS
  ? row.transcript_raw.substring(0, MAX_CHARS) + '\\n[TRUNCATED]'
  : row.transcript_raw;
return [{ json: {
  video_id: row.video_id,
  title: row.title,
  summary_type: summaryType,
  messages: [
    { role: 'system', content: prompt },
    { role: 'user', content: `Title: ${row.title}\\n\\nTranscript:\\n${transcript}` }
  ]
}}];
"""),
        node("http_groq", "Groq Generate Summary", "n8n-nodes-base.httpRequest", 4.2, [1000, 100], {
            "method": "POST",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "sendHeaders": True,
            "headerParameters": {"parameters": [{"name": "Authorization", "value": f"Bearer {groq_key}"}]},
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": '{"model":"llama-3.3-70b-versatile","messages":={{ $json.messages }},"max_tokens":4096}'
        }),
        code_node("code_aggregate", "Extract Summary Content", [1200, 100], """
const groqResp = $input.first().json;
const prep = $('Prepare Summary Request').first().json;
const content = groqResp.choices?.[0]?.message?.content || '';
const usage = groqResp.usage || {};
return [{ json: {
  video_id: prep.video_id,
  summary_type: prep.summary_type,
  content,
  model_used: groqResp.model || 'llama-3.3-70b-versatile',
  tokens_used: usage.total_tokens || 0
}}];
"""),
        pg_node("pg_store", "Store Summary", [1400, 100],
                "INSERT INTO youtube_analyses (video_id, output_type, content, model_used, tokens_used)\nVALUES (\n  '{{ $json.video_id }}',\n  '{{ $json.summary_type }}',\n  '{{ $json.content.replace(/'/g, \"''\") }}',\n  '{{ $json.model_used }}',\n  {{ $json.tokens_used }}\n) ON CONFLICT (video_id, output_type) DO UPDATE\nSET content = EXCLUDED.content, model_used = EXCLUDED.model_used,\n    tokens_used = EXCLUDED.tokens_used, created_at = NOW()\nRETURNING video_id, output_type, tokens_used;",
                PG_CRED_ID),
        code_node("code_new", "Return New Summary", [1600, 100], """
const agg = $('Extract Summary Content').first().json;
const q = $('When Executed by Another Workflow').first().json.query || {};
const TOKEN_LIMIT = 16000;
const content = agg.content || '';
const truncated = content.length > TOKEN_LIMIT;
return [{ json: {
  video_id: agg.video_id,
  type: agg.summary_type,
  cached: false,
  content: truncated ? content.substring(0, TOKEN_LIMIT) + '\\n\\n[TRUNCATED]' : content,
  model_used: agg.model_used,
  tokens_used: agg.tokens_used
}}];
"""),
        node("merge", "Merge Result", "n8n-nodes-base.merge", 3.1, [1800, 0],
             {"mode": "chooseBranch", "chooseBranchMode": "waitForBoth"}),
    ]
    conns = build_connections([
        ("When Executed by Another Workflow", "Check Summary Cache"),
        ("Check Summary Cache", "Cache Hit?"),
        ("Cache Hit?", "Return Cached Summary", 0),
        ("Cache Hit?", "Fetch Transcript", 1),
        ("Fetch Transcript", "Prepare Summary Request"),
        ("Prepare Summary Request", "Groq Generate Summary"),
        ("Groq Generate Summary", "Extract Summary Content"),
        ("Extract Summary Content", "Store Summary"),
        ("Store Summary", "Return New Summary"),
        ("Return Cached Summary", "Merge Result"),
        ("Return New Summary", "Merge Result", 0, 1),
    ])
    return {"name": "tool_get_summary", "nodes": nodes, "connections": conns, "settings": {}}

# ============================================================
# SUB-WORKFLOW 5: compare_videos
# ============================================================
def make_compare_videos():
    groq_key = "{{ $env.GROQ_API_KEY }}"
    nodes = [
        make_trigger(),
        code_node("code_parse", "Parse Input", [200, 0], """
const q = $('When Executed by Another Workflow').first().json.query || {};
const videoIds = Array.isArray(q.video_ids) ? q.video_ids.slice(0, 5) : [];
if (videoIds.length < 2) throw new Error('compare_videos requires at least 2 video_ids');
return [{ json: { video_ids: videoIds, question: q.question || 'Compare these videos' } }];
"""),
        pg_node("pg_summaries", "Fetch Video Summaries", [400, 0],
                "SELECT v.video_id, v.title, v.uploader, a.content as summary\nFROM youtube_videos v\nLEFT JOIN youtube_analyses a ON a.video_id = v.video_id AND a.output_type = 'global'\nWHERE v.video_id = ANY(ARRAY['{{ $json.video_ids.join(\"', '\") }}']::text[]);",
                PG_CRED_ID),
        code_node("code_prompt", "Build Compare Prompt", [600, 0], """
const items = $input.all();
const parseInput = $('Parse Input').first().json;
if (items.length === 0 || items.every(i => !i.json.video_id)) {
  throw new Error('No videos found. Run ingest_video first for all video IDs.');
}
const videoSections = items.map(i => {
  const summary = i.json.summary || 'No summary available - video may not be ingested.';
  return `## ${i.json.title} (ID: ${i.json.video_id})\\nUploader: ${i.json.uploader}\\n\\nSummary:\\n${summary.substring(0, 3000)}`;
}).join('\\n\\n---\\n\\n');
return [{ json: {
  messages: [
    { role: 'system', content: 'You are an expert content analyst. Compare videos objectively and highlight similarities, differences, and unique insights.' },
    { role: 'user', content: `Question: ${parseInput.question}\\n\\nVideos to compare:\\n\\n${videoSections}` }
  ],
  video_ids: parseInput.video_ids,
  question: parseInput.question
}}];
"""),
        node("http_groq", "Groq Compare", "n8n-nodes-base.httpRequest", 4.2, [800, 0], {
            "method": "POST",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "sendHeaders": True,
            "headerParameters": {"parameters": [{"name": "Authorization", "value": f"Bearer {groq_key}"}]},
            "sendBody": True, "specifyBody": "json",
            "jsonBody": '{"model":"llama-3.3-70b-versatile","messages":={{ $json.messages }},"max_tokens":4096}'
        }),
        code_node("code_result", "Format Comparison", [1000, 0], """
const groqResp = $input.first().json;
const prompt = $('Build Compare Prompt').first().json;
const content = groqResp.choices?.[0]?.message?.content || '';
return [{ json: {
  video_ids: prompt.video_ids,
  question: prompt.question,
  comparison: content,
  model_used: groqResp.model,
  tokens_used: groqResp.usage?.total_tokens || 0
}}];
""")
    ]
    conns = build_connections([
        ("When Executed by Another Workflow", "Parse Input"),
        ("Parse Input", "Fetch Video Summaries"),
        ("Fetch Video Summaries", "Build Compare Prompt"),
        ("Build Compare Prompt", "Groq Compare"),
        ("Groq Compare", "Format Comparison"),
    ])
    return {"name": "tool_compare_videos", "nodes": nodes, "connections": conns, "settings": {}}

# ============================================================
# SUB-WORKFLOW 6: ingest_video
# ============================================================
def make_ingest_video():
    groq_key = "{{ $env.GROQ_API_KEY }}"
    nodes = [
        make_trigger(),
        code_node("code_validate", "Validate URL", [200, 0], """
const q = $('When Executed by Another Workflow').first().json.query || {};
const url = q.url || '';
const m = url.match(/(?:v=|youtu\\.be\\/|shorts\\/)([a-zA-Z0-9_-]{11})/);
if (!m) throw new Error(`Invalid YouTube URL: ${url}`);
return [{ json: { url, video_id: m[1] } }];
"""),
        pg_node("pg_check", "Check Existing Video", [400, 0],
                "SELECT video_id, title, status FROM youtube_videos WHERE video_id = '{{ $json.video_id }}' LIMIT 1;",
                PG_CRED_ID),
        node("if_exists", "Already Ingested?", "n8n-nodes-base.if", 2, [600, 0],
             {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                             "conditions": [{"id": "c1", "leftValue": "={{ $json.video_id }}", "rightValue": "", "operator": {"type": "string", "operation": "notEmpty"}}],
                             "combinator": "and"},
              "options": {}}),
        code_node("code_cached", "Return Cached Info", [800, -100], """
const row = $input.first().json;
const v = $('Validate URL').first().json;
return [{ json: {
  video_id: row.video_id,
  title: row.title,
  status: row.status,
  cached: true,
  message: `Video already ingested: ${row.title}`
}}];
"""),
        code_node("code_meta", "Get Video Metadata", [800, 100], """
const { execSync } = require('child_process');
const v = $('Validate URL').first().json;
const dataDir = process.env.DATA_DIR || '/data/youtube';
let stdout = '', stderr = '';
try {
  stdout = execSync(`yt-dlp --dump-json --no-playlist "${v.url}" 2>/dev/null`, {encoding:'utf8', maxBuffer:10*1024*1024, timeout:60000});
} catch(e) {
  stdout = (e.stdout||'').toString('utf8');
  stderr = e.message;
}
let meta = {};
try { meta = JSON.parse(stdout.trim().split('\\n')[0]); } catch(e) {}
if (!meta.id) {
  return [{ json: { video_id: v.video_id, title: v.video_id, uploader: 'Unknown', duration: 0, url: v.url, data_dir: dataDir } }];
}
const maxDuration = parseInt(process.env.MAX_VIDEO_DURATION_SECONDS || '7200');
if (meta.duration > maxDuration) {
  throw new Error(`Video too long: ${meta.duration}s (max: ${maxDuration}s)`);
}
return [{ json: {
  video_id: meta.id,
  title: (meta.title || v.video_id).replace(/'/g, "''"),
  uploader: (meta.uploader || 'Unknown').replace(/'/g, "''"),
  duration: meta.duration || 0,
  url: v.url,
  data_dir: dataDir
}}];
"""),
        code_node("code_download", "Download Audio", [1000, 100], """
const { execSync } = require('child_process');
const meta = $input.first().json;
const videoDir = `${meta.data_dir}/${meta.video_id}`;
let stdout = '', stderr = '';
try {
  stdout = execSync(`mkdir -p "${videoDir}" && yt-dlp -x --audio-format mp3 --audio-quality 5 -o "${videoDir}/audio.%(ext)s" "${meta.url}" 2>&1 | tail -5`, {encoding:'utf8', maxBuffer:5*1024*1024, timeout:600000});
} catch(e) {
  stdout = (e.stdout||'').toString('utf8');
  stderr = e.message;
}
return [{ json: { ...meta, audio_dir: videoDir, download_log: stdout.trim() } }];
"""),
        code_node("code_subtitles", "Try Download Subtitles", [1200, 100], """
const { execSync } = require('child_process');
const meta = $input.first().json;
let stdout = '', stderr = '';
try {
  stdout = execSync(`yt-dlp --write-auto-subs --skip-download --sub-format vtt --sub-langs en -o "${meta.audio_dir}/subs.%(ext)s" "${meta.url}" 2>&1 | tail -3`, {encoding:'utf8', maxBuffer:2*1024*1024, timeout:60000});
} catch(e) {
  stdout = (e.stdout||'').toString('utf8');
}
return [{ json: { ...meta, subtitle_log: stdout.trim() } }];
"""),
        code_node("code_transcript", "Transcribe Audio", [1400, 100], """
const { execSync, spawnSync } = require('child_process');
const fs = require('fs');
const meta = $input.first().json;
// Check for subtitle file first
const subFiles = ['en.vtt','en-orig.vtt','en-US.vtt'].map(f => `${meta.audio_dir}/subs.${f.split('.')[0]}.vtt`);
const vttFile = subFiles.find(f => { try { return fs.existsSync(f); } catch(e) { return false; } });
if (vttFile) {
  try {
    const vtt = fs.readFileSync(vttFile, 'utf8');
    const lines = vtt.split('\\n').filter(l => l && !l.startsWith('WEBVTT') && !l.startsWith('NOTE') && !l.match(/^[0-9]+$/) && !l.match(/^\\d{2}:\\d{2}/) && l.trim());
    const transcript = lines.join(' ').replace(/\\s+/g,' ').trim();
    return [{ json: { ...meta, transcript, source: 'subtitles' } }];
  } catch(e) {}
}
// Find audio file
let audioFile = null;
try {
  const files = fs.readdirSync(meta.audio_dir);
  const audio = files.find(f => f.startsWith('audio.') && (f.endsWith('.mp3')||f.endsWith('.m4a')||f.endsWith('.webm')));
  if (audio) audioFile = `${meta.audio_dir}/${audio}`;
} catch(e) {}
if (!audioFile) {
  return [{ json: { ...meta, transcript: '[Audio download failed - no audio file found]', source: 'error' } }];
}
// Transcribe with Groq Whisper
const fileSize = fs.statSync(audioFile).size;
if (fileSize > 24 * 1024 * 1024) {
  return [{ json: { ...meta, transcript: '[Audio file too large for Whisper - max 24MB]', source: 'error' } }];
}
return [{ json: { ...meta, audio_file: audioFile, needs_whisper: true, source: 'whisper' } }];
"""),
        node("if_whisper", "Needs Whisper?", "n8n-nodes-base.if", 2, [1600, 100],
             {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                             "conditions": [{"id": "c1", "leftValue": "={{ $json.needs_whisper }}", "rightValue": "true", "operator": {"type": "boolean", "operation": "true"}}],
                             "combinator": "and"},
              "options": {}}),
        node("http_whisper", "Call Groq Whisper", "n8n-nodes-base.httpRequest", 4.2, [1800, 50], {
            "method": "POST",
            "url": "https://api.groq.com/openai/v1/audio/transcriptions",
            "sendHeaders": True,
            "headerParameters": {"parameters": [{"name": "Authorization", "value": f"Bearer {groq_key}"}]},
            "sendBody": True,
            "contentType": "multipart-form-data",
            "bodyParameters": {"parameters": [
                {"name": "file", "value": "={{ $json.audio_file }}", "parameterType": "formBinaryData"},
                {"name": "model", "value": "whisper-large-v3"},
                {"name": "response_format", "value": "text"}
            ]}
        }),
        code_node("code_whisper_text", "Set Whisper Transcript", [2000, 50], """
const whisperResp = $input.first().json;
const prev = $('Transcribe Audio').first().json;
const transcript = typeof whisperResp === 'string' ? whisperResp : (whisperResp.text || '');
return [{ json: { ...prev, transcript, needs_whisper: false } }];
"""),
        node("merge_transcript", "Merge Transcript", "n8n-nodes-base.merge", 3.1, [2200, 100],
             {"mode": "chooseBranch", "chooseBranchMode": "waitForBoth"}),
        code_node("code_summary_prep", "Prepare Global Summary", [2400, 100], """
const data = $input.first().json;
const MAX_CHARS = 80000;
const transcript = (data.transcript || '').substring(0, MAX_CHARS);
return [{ json: {
  ...data,
  summary_messages: [
    { role: 'system', content: 'Create a concise summary (~200 words) of this video transcript. Include: main topic, key points, conclusions.' },
    { role: 'user', content: `Title: ${data.title}\\n\\nTranscript:\\n${transcript}` }
  ]
}}];
"""),
        node("http_summary", "Groq Global Summary", "n8n-nodes-base.httpRequest", 4.2, [2600, 100], {
            "method": "POST",
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "sendHeaders": True,
            "headerParameters": {"parameters": [{"name": "Authorization", "value": f"Bearer {groq_key}"}]},
            "sendBody": True, "specifyBody": "json",
            "jsonBody": '{"model":"llama-3.3-70b-versatile","messages":={{ $json.summary_messages }},"max_tokens":1024}'
        }),
        code_node("code_parse_summary", "Parse Summary Response", [2800, 100], """
const groqResp = $input.first().json;
const data = $('Prepare Global Summary').first().json;
const summary = groqResp.choices?.[0]?.message?.content || '';
return [{ json: { ...data, global_summary: summary } }];
"""),
        pg_node("pg_insert_video", "Insert Video to DB", [3000, 100],
                "INSERT INTO youtube_videos (video_id, url, title, uploader, duration, transcript_raw, status)\nVALUES (\n  '{{ $json.video_id }}',\n  '{{ $json.url }}',\n  '{{ $json.title }}',\n  '{{ $json.uploader }}',\n  {{ $json.duration }},\n  '{{ ($json.transcript || '').replace(/'/g, \"''\") }}',\n  'ready'\n) ON CONFLICT (video_id) DO UPDATE\nSET title=EXCLUDED.title, transcript_raw=EXCLUDED.transcript_raw, status='ready', updated_at=NOW()\nRETURNING video_id, title;",
                PG_CRED_ID),
        pg_node("pg_insert_summary", "Insert Global Analysis", [3200, 100],
                "INSERT INTO youtube_analyses (video_id, output_type, content, model_used)\nVALUES (\n  '{{ $('Parse Summary Response').first().json.video_id }}',\n  'global',\n  '{{ $('Parse Summary Response').first().json.global_summary.replace(/'/g, \"''\") }}',\n  'llama-3.3-70b-versatile'\n) ON CONFLICT (video_id, output_type) DO UPDATE\nSET content=EXCLUDED.content, created_at=NOW()\nRETURNING video_id;",
                PG_CRED_ID),
        code_node("code_final", "Format Ingest Response", [3400, 100], """
const data = $('Parse Summary Response').first().json;
return [{ json: {
  video_id: data.video_id,
  title: data.title,
  uploader: data.uploader,
  duration: data.duration,
  transcript_source: data.source || 'unknown',
  summary_preview: (data.global_summary || '').substring(0, 300),
  status: 'ready',
  message: `Successfully ingested: ${data.title}`
}}];
"""),
        node("merge_final", "Merge Final", "n8n-nodes-base.merge", 3.1, [3600, 0],
             {"mode": "chooseBranch", "chooseBranchMode": "waitForBoth"}),
    ]
    conns = build_connections([
        ("When Executed by Another Workflow", "Validate URL"),
        ("Validate URL", "Check Existing Video"),
        ("Check Existing Video", "Already Ingested?"),
        ("Already Ingested?", "Return Cached Info", 0),
        ("Already Ingested?", "Get Video Metadata", 1),
        ("Get Video Metadata", "Download Audio"),
        ("Download Audio", "Try Download Subtitles"),
        ("Try Download Subtitles", "Transcribe Audio"),
        ("Transcribe Audio", "Needs Whisper?"),
        ("Needs Whisper?", "Call Groq Whisper", 0),
        ("Needs Whisper?", "Merge Transcript", 1),  # already transcribed (subtitles)
        ("Call Groq Whisper", "Set Whisper Transcript"),
        ("Set Whisper Transcript", "Merge Transcript", 0, 0),
        ("Merge Transcript", "Prepare Global Summary"),
        ("Prepare Global Summary", "Groq Global Summary"),
        ("Groq Global Summary", "Parse Summary Response"),
        ("Parse Summary Response", "Insert Video to DB"),
        ("Insert Video to DB", "Insert Global Analysis"),
        ("Insert Global Analysis", "Format Ingest Response"),
        ("Return Cached Info", "Merge Final"),
        ("Format Ingest Response", "Merge Final", 0, 1),
    ])
    return {"name": "tool_ingest_video", "nodes": nodes, "connections": conns, "settings": {}}

# ============================================================
# SUB-WORKFLOW 7: analyze_frames
# ============================================================
def make_analyze_frames():
    groq_key = "{{ $env.GROQ_API_KEY }}"
    gemini_key = "{{ $env.GEMINI_API_KEY }}"
    nodes = [
        make_trigger(),
        pg_node("pg_cache", "Check Frames Cache", [200, 0],
                "SELECT content FROM youtube_analyses WHERE video_id = '{{ $('When Executed by Another Workflow').first().json.query.video_id }}' AND output_type = 'frames' ORDER BY created_at DESC LIMIT 1;",
                PG_CRED_ID),
        node("if_cached", "Frames Cached?", "n8n-nodes-base.if", 2, [400, 0],
             {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                             "conditions": [{"id": "c1", "leftValue": "={{ $json.content }}", "rightValue": "", "operator": {"type": "string", "operation": "notEmpty"}}],
                             "combinator": "and"},
              "options": {}}),
        code_node("code_cached", "Return Cached Frames", [600, -100], """
const row = $input.first().json;
const q = $('When Executed by Another Workflow').first().json.query || {};
return [{ json: { video_id: q.video_id, cached: true, content: row.content } }];
"""),
        pg_node("pg_video", "Get Video Info", [600, 100],
                "SELECT video_id, title, duration, url FROM youtube_videos WHERE video_id = '{{ $('When Executed by Another Workflow').first().json.query.video_id }}' LIMIT 1;",
                PG_CRED_ID),
        code_node("code_frames", "Extract Frames", [800, 100], """
const { execSync } = require('child_process');
const fs = require('fs');
const row = $input.first().json;
const q = $('When Executed by Another Workflow').first().json.query || {};
const dataDir = process.env.DATA_DIR || '/data/youtube';
const videoDir = `${dataDir}/${row.video_id}`;
const framesDir = `${videoDir}/frames`;
if (!row.video_id) throw new Error(`Video ${q.video_id} not found. Run ingest_video first.`);
let stdout = '', stderr = '';
try {
  stdout = execSync(`
    mkdir -p "${framesDir}" &&
    VIDEO_FILE=$(find "${videoDir}" -name "*.mp4" -o -name "*.webm" -o -name "*.mkv" 2>/dev/null | head -1) &&
    if [ -n "$VIDEO_FILE" ]; then
      DURATION=${row.duration || 120}
      INTERVAL=$(( DURATION / 30 < 10 ? 10 : DURATION / 30 ))
      ffmpeg -i "$VIDEO_FILE" -vf "fps=1/${INTERVAL}" -frames:v 60 "${framesDir}/frame_%04d.jpg" -y -loglevel error 2>&1 && echo "OK"
    else
      echo "NO_VIDEO_FILE"
    fi
  `, {encoding:'utf8', maxBuffer:5*1024*1024, timeout:300000, shell:'/bin/sh'});
} catch(e) {
  stdout = (e.stdout||'').toString('utf8');
  stderr = e.message;
}
let frames = [];
try {
  const files = fs.readdirSync(framesDir).filter(f => f.endsWith('.jpg'));
  frames = files.sort().slice(0, 60).map(f => `${framesDir}/${f}`);
} catch(e) {}
return [{ json: { ...row, frames_dir: framesDir, frame_files: frames, frame_count: frames.length, extract_log: stdout.trim() } }];
"""),
        code_node("code_analyze", "Analyze Frames with Vision", [1000, 100], """
const https = require('https');
const fs = require('fs');
const videoData = $input.first().json;
const frameFiles = videoData.frame_files || [];
if (frameFiles.length === 0) {
  return [{ json: {
    video_id: videoData.video_id,
    title: videoData.title,
    frame_count: 0,
    timeline: [],
    summary: 'No frames available for analysis.',
    model_used: 'none'
  }}];
}
function readFileAsBase64(path) {
  return fs.readFileSync(path).toString('base64');
}
function callGroqVision(base64, prompt, apiKey) {
  return new Promise((resolve, reject) => {
    const body = JSON.stringify({
      model: 'meta-llama/llama-4-scout-17b-16e-instruct',
      messages: [{
        role: 'user',
        content: [
          { type: 'text', text: prompt },
          { type: 'image_url', image_url: { url: `data:image/jpeg;base64,${base64}` } }
        ]
      }],
      max_tokens: 200
    });
    const req = https.request({
      hostname: 'api.groq.com',
      path: '/openai/v1/chat/completions',
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${apiKey}`,
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(body)
      }
    }, res => {
      let data = '';
      res.on('data', c => data += c);
      res.on('end', () => {
        try { resolve(JSON.parse(data)); } catch(e) { resolve({ choices: [{ message: { content: 'Parse error' } }] }); }
      });
    });
    req.on('error', reject);
    req.write(body);
    req.end();
  });
}
const groqKey = process.env.GROQ_API_KEY || '';
const timeline = [];
const sampleFrames = frameFiles.slice(0, 20); // analyze max 20 frames
for (let i = 0; i < sampleFrames.length; i++) {
  try {
    const base64 = readFileAsBase64(sampleFrames[i]);
    const prompt = `Briefly describe what you see in this video frame (1-2 sentences). Focus on: text/slides, diagrams, people, actions.`;
    const result = await callGroqVision(base64, prompt, groqKey);
    timeline.push({
      frame: i + 1,
      file: sampleFrames[i],
      description: result.choices?.[0]?.message?.content || 'N/A'
    });
  } catch(e) {
    timeline.push({ frame: i + 1, file: sampleFrames[i], description: `Error: ${e.message}` });
  }
}
const overallSummary = timeline.map((t, i) => `Frame ${t.frame}: ${t.description}`).join('\\n');
return [{ json: {
  video_id: videoData.video_id,
  title: videoData.title,
  frame_count: timeline.length,
  timeline,
  summary: overallSummary,
  model_used: 'llama-4-scout'
}}];
"""),
        pg_node("pg_store", "Store Frames Analysis", [1200, 100],
                "INSERT INTO youtube_analyses (video_id, output_type, content, model_used)\nVALUES (\n  '{{ $json.video_id }}',\n  'frames',\n  '{{ JSON.stringify($json).replace(/'/g, \"''\") }}',\n  '{{ $json.model_used }}'\n) ON CONFLICT (video_id, output_type) DO UPDATE\nSET content=EXCLUDED.content, model_used=EXCLUDED.model_used, created_at=NOW()\nRETURNING video_id;",
                PG_CRED_ID),
        code_node("code_result", "Format Frames Result", [1400, 100], """
const data = $('Analyze Frames with Vision').first().json;
const TOKEN_LIMIT = 16000;
const content = JSON.stringify(data);
const result = content.length > TOKEN_LIMIT
  ? { ...data, timeline: data.timeline.slice(0, 10) }
  : data;
return [{ json: result }];
"""),
        node("merge", "Merge Frames", "n8n-nodes-base.merge", 3.1, [1600, 0],
             {"mode": "chooseBranch", "chooseBranchMode": "waitForBoth"}),
    ]
    conns = build_connections([
        ("When Executed by Another Workflow", "Check Frames Cache"),
        ("Check Frames Cache", "Frames Cached?"),
        ("Frames Cached?", "Return Cached Frames", 0),
        ("Frames Cached?", "Get Video Info", 1),
        ("Get Video Info", "Extract Frames"),
        ("Extract Frames", "Analyze Frames with Vision"),
        ("Analyze Frames with Vision", "Store Frames Analysis"),
        ("Store Frames Analysis", "Format Frames Result"),
        ("Return Cached Frames", "Merge Frames"),
        ("Format Frames Result", "Merge Frames", 0, 1),
    ])
    return {"name": "tool_analyze_frames", "nodes": nodes, "connections": conns, "settings": {}}

# ============================================================
# MCP SERVER WORKFLOW
# ============================================================
def make_mcp_server(tool_workflow_ids, bearer_cred_id):
    """Build the MCP server workflow with toolWorkflow nodes."""
    tools = [
        ("ingest_video", "tool_ingest_video", "Download, transcribe, and store a YouTube video. Call this first for any new YouTube URL."),
        ("get_summary", "tool_get_summary", "Generate or retrieve a summary of an ingested video. Types: global (~300 words), detailed (chapters), book (long-form)."),
        ("analyze_frames", "tool_analyze_frames", "Extract and analyze video frames using vision AI. Use only when visual content matters."),
        ("search_videos", "tool_search_videos", "Full-text search across all ingested video transcripts and titles."),
        ("list_videos", "tool_list_videos", "List all ingested videos with pagination."),
        ("get_raw_transcript", "tool_get_raw_transcript", "Retrieve the full raw transcript of a video. WARNING: Can be 20K+ tokens."),
        ("compare_videos", "tool_compare_videos", "Compare multiple ingested videos on a specific question. Max 5 videos."),
    ]

    mcp_node = {
        "id": "mcp-trigger",
        "name": "MCP Server Trigger",
        "type": "@n8n/n8n-nodes-langchain.mcpTrigger",
        "typeVersion": 2,
        "position": [600, 300],
        "webhookId": "youtube-agent",
        "parameters": {"path": "youtube-agent", "authentication": "bearerAuth"},
        "credentials": {"httpBearerAuth": {"id": bearer_cred_id, "name": "YouTube MCP Bearer"}}
    }

    nodes = [mcp_node]
    connections = {}

    for i, (tool_name, wf_name, description) in enumerate(tools):
        wf_id = tool_workflow_ids.get(wf_name, "")
        tool_node_id = f"tool-{tool_name}"
        tool_node_name = f"Tool: {tool_name}"
        x_pos = 200 + (i % 4) * 200
        y_pos = -200 + (i // 4) * 200

        tool_node = {
            "id": tool_node_id,
            "name": tool_node_name,
            "type": "@n8n/n8n-nodes-langchain.toolWorkflow",
            "typeVersion": 2.1,
            "position": [x_pos, y_pos],
            "parameters": {
                "name": tool_name,
                "description": description,
                "source": "database",
                "workflowId": {"__rl": True, "value": wf_id, "mode": "id"},
                "workflowInputs": {"mappingMode": "defineBelow", "value": None, "matchingColumns": [], "schema": [], "attemptToAutoMatch": False}
            }
        }
        nodes.append(tool_node)

        # Connect tool to trigger (ai_tool connection)
        if tool_node_name not in connections:
            connections[tool_node_name] = {}
        connections[tool_node_name]["ai_tool"] = [[{
            "node": "MCP Server Trigger",
            "type": "ai_tool",
            "index": 0
        }]]

    return {
        "name": "YouTube MCP Server",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"}
    }

# ============================================================
# MAIN
# ============================================================
def import_workflow(wf_data):
    """Import a workflow via n8n API and return its ID."""
    # Strip fields that API doesn't accept
    for field in ["id", "active", "tags", "createdAt", "updatedAt", "versionId"]:
        wf_data.pop(field, None)
    result = api("POST", "/workflows", wf_data)
    wf_id = result.get("id")
    if not wf_id:
        print(f"FAILED to import {wf_data.get('name')}: {json.dumps(result)[:200]}")
        return None
    print(f"Imported '{wf_data.get('name')}' → ID: {wf_id}")
    return wf_id

def publish_workflow(wf_id):
    """Set activeVersionId = versionId to publish the workflow."""
    info = api("GET", f"/workflows/{wf_id}")
    version_id = info.get("versionId")
    if not version_id:
        print(f"  [warn] No versionId for {wf_id}")
        return
    # Use psql to set activeVersionId directly
    sql = f"UPDATE workflow_entity SET \"activeVersionId\" = '{version_id}', active = true WHERE id = '{wf_id}';"
    subprocess.run(["docker", "exec", "n8n-postgres", "psql", "-U", "n8n", "-d", "n8n", "-c", sql],
                   capture_output=True)
    print(f"  Published workflow {wf_id} (versionId: {version_id[:8]}...)")

def delete_old_youtube_workflows():
    """Delete the old youtube_ingestion and youtube_analysis workflows."""
    for wf_id in ["ymCsu3b2l9wbmtzb", "48bGRTSQ0gTZJjYJ"]:
        result = api("DELETE", f"/workflows/{wf_id}")
        print(f"Deleted old workflow {wf_id}: {result}")

def main():
    print("=== YouTube MCP Server Setup ===\n")

    # Get or create bearer credential
    global BEARER_CRED_ID
    BEARER_CRED_ID = get_or_create_bearer_cred()
    if not BEARER_CRED_ID:
        print("ERROR: Could not create bearer credential")
        sys.exit(1)

    # Build and import all 7 sub-workflows
    sub_workflows = {
        "tool_list_videos": make_list_videos,
        "tool_search_videos": make_search_videos,
        "tool_get_raw_transcript": make_get_raw_transcript,
        "tool_get_summary": make_get_summary,
        "tool_compare_videos": make_compare_videos,
        "tool_ingest_video": make_ingest_video,
        "tool_analyze_frames": make_analyze_frames,
    }

    tool_workflow_ids = {}
    print("\n--- Importing sub-workflows ---")
    for wf_name, builder in sub_workflows.items():
        wf_data = builder()
        wf_id = import_workflow(wf_data)
        if wf_id:
            tool_workflow_ids[wf_name] = wf_id
            publish_workflow(wf_id)

    print(f"\nSub-workflow IDs: {json.dumps(tool_workflow_ids, indent=2)}")

    # Build and import the MCP server workflow
    print("\n--- Importing MCP Server workflow ---")
    mcp_wf = make_mcp_server(tool_workflow_ids, BEARER_CRED_ID)
    mcp_id = import_workflow(mcp_wf)
    if mcp_id:
        publish_workflow(mcp_id)

    # Delete old workflows
    print("\n--- Cleaning up old workflows ---")
    delete_old_youtube_workflows()

    # Restart n8n to reload workflows
    print("\n--- Restarting n8n ---")
    subprocess.run(["docker", "compose", "-f", "/home/bran9910/n8n/docker-compose.yml", "restart", "n8n"],
                   capture_output=True)
    print("Waiting for n8n to start...")
    time.sleep(25)

    # Test MCP endpoint
    print("\n--- Testing MCP endpoint ---")
    result = subprocess.run([
        "curl", "-s", "-i", "-X", "POST",
        "https://diney-n8n.duckdns.org/mcp/youtube-agent",
        "-H", "Authorization: Bearer ${N8N_MCP_TOKEN}",
        "-H", "Content-Type: application/json",
        "-H", "Accept: application/json, text/event-stream",
        "-d", '{"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"1.0"}},"id":1}'
    ], capture_output=True, text=True, timeout=30)

    print("Response:", result.stdout[-500:])
    session_id = None
    for line in result.stdout.split('\n'):
        if line.lower().startswith('mcp-session-id:'):
            session_id = line.split(':', 1)[1].strip()
            break

    if session_id:
        print(f"\nGot session ID: {session_id}")
        print("Testing tools/list...")
        tools_result = subprocess.run([
            "curl", "-s", "-X", "POST",
            "https://diney-n8n.duckdns.org/mcp/youtube-agent",
            "-H", "Authorization: Bearer ${N8N_MCP_TOKEN}",
            "-H", "Content-Type: application/json",
            "-H", "Accept: application/json, text/event-stream",
            "-H", f"mcp-session-id: {session_id}",
            "-d", '{"jsonrpc":"2.0","method":"tools/list","params":{},"id":2}'
        ], capture_output=True, text=True, timeout=15)
        print("Tools:", tools_result.stdout[:1000])

    print("\n=== Setup complete ===")
    print(f"MCP Server workflow ID: {mcp_id}")
    print(f"Bearer credential ID: {BEARER_CRED_ID}")
    print(f"Sub-workflow IDs: {tool_workflow_ids}")

if __name__ == "__main__":
    main()
