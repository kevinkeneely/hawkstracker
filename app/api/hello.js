// Diagnostic endpoint — proves the api/ folder is being picked up by Vercel.
// Hit /api/hello, expect {"ok": true, "message": "api route detected"}.
// Delete after verifying the mechanism works.
export default function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store')
  return res.status(200).json({
    ok: true,
    message: 'api route detected',
    receivedPath: req.url,
    timestamp: new Date().toISOString(),
  })
}
