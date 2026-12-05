// Base URL for Vercel Blob public-store assets.
//
// Our Blob store (hawkstracker-boxscores, created Dec 4 2026) serves files
// at https://<store-id>.public.blob.vercel-storage.com/<pathname>. The
// store-id slug is derived from BLOB_STORE_ID by lowercasing and dropping
// the "store_" prefix.
//
// If the store is ever recreated or rotated, update this base and also the
// BLOB_READ_WRITE_TOKEN in .env + Vercel project env vars.
export const BLOB_BOXSCORE_BASE =
  'https://jibahjckpjx8nv7k.public.blob.vercel-storage.com/boxscores'
