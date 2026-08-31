-- =============================================================
-- migrations/003_funding_oi_context.sql
-- Schema version: 3
-- Adds source/raw-context columns for funding and open-interest samples.
-- All timestamps remain integer ms epoch UTC.
-- Decimal values remain TEXT to avoid float drift.
-- =============================================================

ALTER TABLE funding ADD COLUMN premium TEXT;
ALTER TABLE funding ADD COLUMN index_price TEXT;
ALTER TABLE funding ADD COLUMN source TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE funding ADD COLUMN snapshot_json TEXT NOT NULL DEFAULT '{}';

ALTER TABLE open_interest ADD COLUMN source TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE open_interest ADD COLUMN snapshot_json TEXT NOT NULL DEFAULT '{}';
