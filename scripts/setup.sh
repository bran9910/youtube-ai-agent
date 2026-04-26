#!/bin/sh
# youtube-ai-agent — One-command VPS setup
# Usage: ./scripts/setup.sh [--skip-deps] [--skip-db]
# Compatible with Ubuntu/Debian ARM64 and x86_64

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
SKIP_DEPS=0
SKIP_DB=0

info()    { printf '\033[0;34m[INFO]\033[0m  %s\n' "$1"; }
ok()      { printf '\033[0;32m[OK]\033[0m    %s\n' "$1"; }
warn()    { printf '\033[0;33m[WARN]\033[0m  %s\n' "$1"; }
error()   { printf '\033[0;31m[ERROR]\033[0m %s\n' "$1" >&2; exit 1; }
section() { printf '\n\033[1;37m=== %s ===\033[0m\n' "$1"; }

# Parse arguments
for arg in "$@"; do
  case "$arg" in
    --skip-deps) SKIP_DEPS=1 ;;
    --skip-db)   SKIP_DB=1 ;;
  esac
done

section "youtube-ai-agent Setup"
info "Project directory: $PROJECT_DIR"

# Check OS
section "System Check"
if [ -f /etc/os-release ]; then
  . /etc/os-release
  info "OS: $PRETTY_NAME"
  case "$ID_LIKE $ID" in
    *debian*|*ubuntu*) ok "Ubuntu/Debian detected" ;;
    *) warn "Non-Debian OS detected. Script may need adaptation." ;;
  esac
fi

ARCH=$(uname -m)
info "Architecture: $ARCH"

# Install dependencies
if [ "$SKIP_DEPS" -eq 0 ]; then
  section "Installing Dependencies"
  sh "$SCRIPT_DIR/install_dependencies.sh"
else
  info "Skipping dependency installation (--skip-deps)"
fi

# Create data directories
section "Creating Data Directories"
DATA_DIR="${DATA_DIR:-/data/youtube}"
for dir in "$DATA_DIR/audio" "$DATA_DIR/subs" "$DATA_DIR/frames"; do
  if mkdir -p "$dir" 2>/dev/null; then
    ok "Created: $dir"
  else
    warn "Could not create $dir — trying with sudo..."
    sudo mkdir -p "$dir"
    sudo chown -R "$(whoami):$(whoami)" "$DATA_DIR"
    ok "Created with sudo: $dir"
  fi
done

# Set permissions (for n8n process user)
if id n8n > /dev/null 2>&1; then
  sudo chown -R n8n:n8n "$DATA_DIR" 2>/dev/null || true
  ok "Set ownership to n8n:n8n for $DATA_DIR"
fi

# Setup .env
section "Environment Configuration"
ENV_FILE="$PROJECT_DIR/.env"
ENV_EXAMPLE="$PROJECT_DIR/.env.example"

if [ -f "$ENV_FILE" ]; then
  warn ".env already exists — skipping copy. Edit it manually if needed."
else
  cp "$ENV_EXAMPLE" "$ENV_FILE"
  ok "Copied .env.example → .env"
  warn "IMPORTANT: Edit $ENV_FILE and fill in your API keys before continuing."
  printf '\n  Required values to fill:\n'
  printf '    - GROQ_API_KEY\n'
  printf '    - ANTHROPIC_API_KEY\n'
  printf '    - N8N_VPS_URL\n'
  printf '    - N8N_MCP_TOKEN (generate with: openssl rand -base64 32)\n'
  printf '    - POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB\n\n'
  printf 'Press ENTER after editing .env to continue, or Ctrl+C to exit...'
  read -r _
fi

# Load .env
if [ -f "$ENV_FILE" ]; then
  # shellcheck disable=SC1090
  export $(grep -v '^#' "$ENV_FILE" | grep -v '^$' | xargs) 2>/dev/null || true
fi

# Apply database schema
if [ "$SKIP_DB" -eq 0 ]; then
  section "Database Setup"

  POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
  POSTGRES_PORT="${POSTGRES_PORT:-5432}"
  POSTGRES_DB="${POSTGRES_DB:-youtube_agent}"
  POSTGRES_USER="${POSTGRES_USER:-}"

  if [ -z "$POSTGRES_USER" ]; then
    warn "POSTGRES_USER not set — skipping database setup. Run manually:"
    info "psql -U your_user -d your_db -f $PROJECT_DIR/database/schema.sql"
  else
    info "Applying schema to $POSTGRES_DB on $POSTGRES_HOST:$POSTGRES_PORT..."

    # Create database if not exists
    PGPASSWORD="${POSTGRES_PASSWORD}" psql \
      -h "$POSTGRES_HOST" \
      -p "$POSTGRES_PORT" \
      -U "$POSTGRES_USER" \
      -tc "SELECT 1 FROM pg_database WHERE datname='$POSTGRES_DB'" \
      | grep -q 1 || \
    PGPASSWORD="${POSTGRES_PASSWORD}" createdb \
      -h "$POSTGRES_HOST" \
      -p "$POSTGRES_PORT" \
      -U "$POSTGRES_USER" \
      "$POSTGRES_DB" 2>/dev/null && ok "Database '$POSTGRES_DB' created" || true

    PGPASSWORD="${POSTGRES_PASSWORD}" psql \
      -h "$POSTGRES_HOST" \
      -p "$POSTGRES_PORT" \
      -U "$POSTGRES_USER" \
      -d "$POSTGRES_DB" \
      -f "$PROJECT_DIR/database/schema.sql" -q && ok "Schema applied successfully"
  fi
else
  info "Skipping database setup (--skip-db)"
fi

# Setup MCP config
section "MCP Configuration"
MCP_FILE="$PROJECT_DIR/mcp/.mcp.json"
N8N_URL="${N8N_VPS_URL:-YOUR_N8N_URL}"
MCP_TOKEN="${N8N_MCP_TOKEN:-YOUR_MCP_TOKEN}"

info "MCP config is at: $MCP_FILE"
info "MCP endpoint will be: ${N8N_URL}/mcp/youtube-agent"
warn "After importing workflows to n8n, copy mcp/.mcp.json to your Claude Code project root."

# Generate token suggestion
if command -v openssl > /dev/null 2>&1; then
  SUGGESTED_TOKEN=$(openssl rand -base64 32)
  info "Suggested MCP token (copy to .env N8N_MCP_TOKEN): $SUGGESTED_TOKEN"
fi

# Final instructions
section "Setup Complete"
ok "youtube-ai-agent is ready!"
printf '\n\033[1mNext steps:\033[0m\n'
printf '  1. Edit .env with your API keys (if not done)\n'
printf '  2. Import n8n/workflows/ into n8n UI (File > Import)\n'
printf '  3. Configure PostgreSQL credentials in n8n\n'
printf '  4. Set GROQ_API_KEY and ANTHROPIC_API_KEY in n8n environment\n'
printf '  5. Activate both workflows in n8n\n'
printf '  6. Copy mcp/.mcp.json to your project root\n'
printf '  7. Run: scripts/test_pipeline.sh\n'
printf '\n  Full guide: docs/n8n-setup.md\n\n'
