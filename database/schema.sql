-- youtube-ai-agent database schema
-- PostgreSQL 14+

CREATE TABLE IF NOT EXISTS youtube_videos (
  id            SERIAL PRIMARY KEY,
  video_id      VARCHAR(20) UNIQUE NOT NULL,
  url           TEXT NOT NULL,
  title         TEXT,
  duration      INTEGER,
  uploader      TEXT,
  transcript_raw TEXT,
  frames_dir    TEXT,
  status        VARCHAR(20) DEFAULT 'pending',
  created_at    TIMESTAMP DEFAULT NOW(),
  updated_at    TIMESTAMP DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS youtube_analyses (
  id           SERIAL PRIMARY KEY,
  video_id     VARCHAR(20) REFERENCES youtube_videos(video_id) ON DELETE CASCADE,
  output_type  VARCHAR(20) NOT NULL, -- global | detailed | book | frames
  content      TEXT,
  model_used   TEXT,
  tokens_used  INTEGER,
  created_at   TIMESTAMP DEFAULT NOW()
);

-- Full-text search index on transcript + title
CREATE INDEX IF NOT EXISTS idx_transcript_search
  ON youtube_videos USING gin(to_tsvector('english', COALESCE(transcript_raw, '') || ' ' || COALESCE(title, '')));

CREATE INDEX IF NOT EXISTS idx_analyses_video_type
  ON youtube_analyses(video_id, output_type);

CREATE INDEX IF NOT EXISTS idx_videos_status
  ON youtube_videos(status);

-- Auto-update updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS update_youtube_videos_updated_at ON youtube_videos;
CREATE TRIGGER update_youtube_videos_updated_at
  BEFORE UPDATE ON youtube_videos
  FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
