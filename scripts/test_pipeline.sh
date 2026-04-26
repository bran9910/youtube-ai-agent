#!/bin/sh
# youtube-ai-agent — End-to-end pipeline test
# Usage: ./scripts/test_pipeline.sh [youtube_url]
# Default test URL: Rick Astley - Never Gonna Give You Up (short, reliable)

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
TEST_URL="${1:-https://www.youtube.com/watch?v=dQw4w9WgXcQ}"
TEST_VIDEO_ID="dQw4w9WgXcQ"
PASS=0
FAIL=0

info()  { printf '\033[0;34m[TEST]\033[0m  %s\n' "$1"; }
ok()    { printf '\033[0;32m[PASS]\033[0m  %s\n' "$1"; PASS=$((PASS+1)); }
fail()  { printf '\033[0;31m[FAIL]\033[0m  %s\n' "$1"; FAIL=$((FAIL+1)); }
warn()  { printf '\033[0;33m[WARN]\033[0m  %s\n' "$1"; }
section() { printf '\n\033[1;37m=== %s ===\033[0m\n' "$1"; }

# Load .env
if [ -f "$PROJECT_DIR/.env" ]; then
  export $(grep -v '^#' "$PROJECT_DIR/.env" | grep -v '^$' | xargs) 2>/dev/null || true
fi

N8N_URL="${N8N_VPS_URL:-}"
MCP_TOKEN="${N8N_MCP_TOKEN:-}"
POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_DB="${POSTGRES_DB:-youtube_agent}"
POSTGRES_USER="${POSTGRES_USER:-}"
DATA_DIR="${DATA_DIR:-/data/youtube}"

section "Pre-flight Checks"

# Check dependencies
for cmd in yt-dlp ffmpeg curl jq psql; do
  if command -v "$cmd" > /dev/null 2>&1; then
    ok "$cmd is installed"
  else
    fail "$cmd is NOT installed"
  fi
done

# Check data directories
for dir in "$DATA_DIR/audio" "$DATA_DIR/subs" "$DATA_DIR/frames"; do
  if [ -d "$dir" ] && [ -w "$dir" ]; then
    ok "Directory writable: $dir"
  else
    fail "Directory missing or not writable: $dir (run scripts/setup.sh)"
  fi
done

# Check environment variables
for var in GROQ_API_KEY N8N_VPS_URL N8N_MCP_TOKEN POSTGRES_USER; do
  VAL=$(eval echo "\${$var}")
  if [ -n "$VAL" ] && [ "$VAL" != "your_${var}_here" ]; then
    ok "$var is set"
  else
    fail "$var is not configured in .env"
  fi
done

# Check PostgreSQL connection
section "Database Check"
if [ -n "$POSTGRES_USER" ]; then
  if PGPASSWORD="$POSTGRES_PASSWORD" psql -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" \
      -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT 1;" > /dev/null 2>&1; then
    ok "PostgreSQL connection successful"
  else
    fail "PostgreSQL connection failed (check .env credentials)"
  fi

  # Check tables exist
  TABLE_COUNT=$(PGPASSWORD="$POSTGRES_PASSWORD" psql -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" \
    -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t \
    -c "SELECT count(*) FROM information_schema.tables WHERE table_name IN ('youtube_videos','youtube_analyses');" 2>/dev/null | tr -d ' ')
  if [ "$TABLE_COUNT" = "2" ]; then
    ok "Database tables exist (youtube_videos, youtube_analyses)"
  else
    fail "Database tables missing. Run: psql -U \$POSTGRES_USER -d \$POSTGRES_DB -f database/schema.sql"
  fi
else
  warn "POSTGRES_USER not set — skipping database tests"
fi

# Check n8n reachability
section "n8n Check"
if [ -n "$N8N_URL" ]; then
  HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 "$N8N_URL" 2>/dev/null || echo "000")
  if [ "$HTTP_CODE" != "000" ]; then
    ok "n8n reachable at $N8N_URL (HTTP $HTTP_CODE)"
  else
    fail "n8n not reachable at $N8N_URL (timeout or connection refused)"
  fi
else
  warn "N8N_VPS_URL not set — skipping n8n check"
fi

# Check MCP endpoint
section "MCP Endpoint Check"
if [ -n "$N8N_URL" ] && [ -n "$MCP_TOKEN" ]; then
  MCP_ENDPOINT="${N8N_URL}/mcp/youtube-agent"
  MCP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 10 \
    -H "Authorization: Bearer $MCP_TOKEN" \
    "$MCP_ENDPOINT" 2>/dev/null || echo "000")
  if [ "$MCP_CODE" = "200" ] || [ "$MCP_CODE" = "405" ]; then
    ok "MCP endpoint reachable: $MCP_ENDPOINT"
  elif [ "$MCP_CODE" = "401" ]; then
    fail "MCP endpoint returned 401 Unauthorized — check N8N_MCP_TOKEN"
  elif [ "$MCP_CODE" = "404" ]; then
    fail "MCP endpoint not found (404) — ensure workflows are imported AND activated in n8n"
  else
    warn "MCP endpoint returned HTTP $MCP_CODE — ensure both workflows are active"
  fi
fi

# Test yt-dlp with test URL
section "yt-dlp Test"
info "Testing yt-dlp with: $TEST_URL"
YTDLP_OUT=$(yt-dlp --no-warnings -j --skip-download "$TEST_URL" 2>&1 | head -c 1000 || echo "ERROR")
if echo "$YTDLP_OUT" | grep -q '"id"'; then
  VIDEO_TITLE=$(echo "$YTDLP_OUT" | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(d.get('title','?'))" 2>/dev/null || echo "parsed")
  ok "yt-dlp metadata fetch successful: $VIDEO_TITLE"
else
  fail "yt-dlp metadata fetch failed. Output: $(echo "$YTDLP_OUT" | head -c 200)"
fi

# Test Groq API
section "Groq API Test"
if [ -n "$GROQ_API_KEY" ] && [ "$GROQ_API_KEY" != "your_groq_api_key_here" ]; then
  GROQ_RESP=$(curl -s --max-time 15 -X POST "https://api.groq.com/openai/v1/chat/completions" \
    -H "Authorization: Bearer $GROQ_API_KEY" \
    -H "Content-Type: application/json" \
    -d '{"model":"llama-3.3-70b-versatile","messages":[{"role":"user","content":"Reply with exactly: OK"}],"max_tokens":5}' 2>/dev/null || echo "ERROR")
  if echo "$GROQ_RESP" | grep -q '"content"'; then
    ok "Groq API connection successful"
  elif echo "$GROQ_RESP" | grep -q '"error"'; then
    ERROR_MSG=$(echo "$GROQ_RESP" | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(d.get('error',{}).get('message','unknown'))" 2>/dev/null || echo "unknown")
    fail "Groq API error: $ERROR_MSG"
  else
    fail "Groq API unreachable or invalid key"
  fi
else
  warn "GROQ_API_KEY not set — skipping Groq test"
fi

# Summary
section "Test Summary"
TOTAL=$((PASS + FAIL))
printf '\n  Passed: \033[0;32m%d\033[0m / %d\n' "$PASS" "$TOTAL"
printf '  Failed: \033[0;31m%d\033[0m / %d\n\n' "$FAIL" "$TOTAL"

if [ "$FAIL" -eq 0 ]; then
  printf '\033[0;32m✓ All tests passed! Pipeline is ready.\033[0m\n\n'
  printf 'To test a full ingestion, use Claude Code with the ingest_video MCP tool:\n'
  printf '  > Use ingest_video with url "%s"\n\n' "$TEST_URL"
  exit 0
else
  printf '\033[0;31m✗ %d test(s) failed. Fix issues above before using the pipeline.\033[0m\n\n' "$FAIL"
  printf 'See docs/troubleshooting.md for help.\n\n'
  exit 1
fi
