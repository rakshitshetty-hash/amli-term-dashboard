// Latest run of the report workflow, for the upload page's progress line.
const REPO = 'rakshitshetty-hash/amli-term-dashboard';
export default async function handler(req, res) {
  const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/report.yml/runs?per_page=1`, {
    headers: { Authorization: `Bearer ${process.env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json' },
  });
  if (!r.ok) return res.status(502).json({ error: `GitHub ${r.status}` });
  const run = (await r.json()).workflow_runs?.[0];
  res.setHeader('Cache-Control', 'no-store');
  res.status(200).json(run ? { status: run.status, conclusion: run.conclusion, created: run.created_at, updated: run.updated_at } : {});
}
