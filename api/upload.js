// Issues a one-time token so the browser can upload the report straight to Vercel Blob
// (the report is ~30 MB, over the 4.5 MB limit for a normal function request).
import { handleUpload } from '@vercel/blob/client';
import { passwordOk } from './_auth.js';

export default async function handler(req, res) {
  try {
    const json = await handleUpload({
      body: req.body,
      request: req,
      onBeforeGenerateToken: async (pathname, clientPayload) => {
        let p = {}; try { p = JSON.parse(clientPayload || '{}'); } catch {}
        if (!passwordOk(p.password)) throw new Error('Wrong password');
        if (!/^reports\/[^/]+\.xlsb$/i.test(pathname)) throw new Error('Pick the consolidated report (.xlsb)');
        return { maximumSizeInBytes: 200 * 1024 * 1024, addRandomSuffix: true };
      },
      onUploadCompleted: async () => {},
    });
    res.status(200).json(json);
  } catch (e) {
    res.status(400).json({ error: e.message });
  }
}
