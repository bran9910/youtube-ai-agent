-- Migration 001: Initial schema
-- Run once to initialize the youtube_agent database
-- Usage: psql -U $POSTGRES_USER -d $POSTGRES_DB -f 001_initial.sql

\echo 'Applying migration 001: initial schema...'

\i ../schema.sql

\echo 'Migration 001 complete.'
