// Base URL for Cloudflare R2 public object storage.
//
// Our bucket (hawkstracker-boxscores, created Dec 5 2026 after migrating
// off Vercel Blob which blew through its Hobby plan advanced-ops limit)
// is served at a pub-<hash>.r2.dev public URL. The hash is assigned by
// Cloudflare when public access is enabled and never changes for a given
// bucket.
//
// If the bucket is ever recreated or we move providers, update this
// base here AND the R2_PUBLIC_URL_BASE constant in pipeline/blob_storage.py
// (the pipeline hardcodes its own copy for returning upload URLs).
export const BLOB_BOXSCORE_BASE =
  'https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev/boxscores'

// Phase 1 of the PBP pipeline (Dec 24, 2026) — namespaced by season for
// folder-level housekeeping. Not consumed by the frontend yet; added
// here so Phase 2 derivations can read from a single constant.
// See claude/pbp-pipeline-plan.md.
export const BLOB_PBP_BASE =
  'https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev/pbp'
