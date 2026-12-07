import { timingSafeEqual } from 'node:crypto';
// Upload password lives in the Vercel env var UPLOAD_PASSWORD.
export function passwordOk(given) {
  const want = process.env.UPLOAD_PASSWORD || '';
  const a = Buffer.from(String(given || '')), b = Buffer.from(want);
  return want.length > 0 && a.length === b.length && timingSafeEqual(a, b);
}
