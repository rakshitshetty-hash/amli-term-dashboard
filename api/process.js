// After the upload: clears older uploads and starts the GitHub workflow that rebuilds
// prospecting.json and creatives-perf.json. Needs GITHUB_TOKEN (fine-grained, this repo, Actions: read & write).
import { list, del } from '@vercel/blob';
import { passwordOk } from './_auth.js';

const REPO = 'rakshitshetty-hash/amli-term-dashboard';

export default async function handler(req, res) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'POST only' });
  const { url, name, password } = req.body || {};
  if (!passwordOk(password)) return res.status(401).json({ error: 'Wrong password' });
  let u; try { u = new URL(url); } catch { return res.status(400).json({ error: 'Bad file link' }); }
  if (u.protocol !== 'https:' || !u.hostname.endsWith('.blob.vercel-storage.com'))
    return res.status(400).json({ error: 'Bad file link' });

  try {
    const { blobs } = await list({ prefix: 'reports/' });
    const old = blobs.filter(b => b.url !== url).map(b => b.url);
    if (old.length) await del(old);
  } catch (e) { /* cleanup is best-effort */ }

  const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/report.yml/dispatches`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${process.env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json',
               'X-GitHub-Api-Version': '2022-11-28' },
    body: JSON.stringify({ ref: 'main', inputs: { url, name: String(name || 'report.xlsb').slice(0, 120) } }),
  });
  if (!r.ok) return res.status(502).json({ error: `Couldn't start processing (GitHub ${r.status})` });
  res.status(200).json({ ok: true, started: new Date().toISOString() });
}
