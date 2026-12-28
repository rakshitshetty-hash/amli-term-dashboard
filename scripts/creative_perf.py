"""Builds public/creatives-perf.json: Meta prospecting spend, QQ-G and CPQQG for each
creative on the Reels and Statics tabs.

Input: the AMLI GA4 Term Consolidated Report (.xlsb), sheet "OTP GA4 Report",
rows with Channel = Meta and Theme1 = Prospecting, plus public/creatives-weekly.json.

Matching a tracker row to Meta ads (all matched ads are added together, "-Copy" ads included):
  1. config/creative_ad_map.json, if it lists the row: {"<tracker name>": ["<ad name part>", ...]}
  2. otherwise the tracker name (letters and digits only) appears in the ad name, or the
     tracker name's first word (4+ letters) is a whole part of the ad name and the ad's
     language matches the row's language.
  Ads launched more than 7 days before the row was logged are ignored (older ads that
  reuse a name, such as an earlier Hindi_family).

    python3 scripts/creative_perf.py --report <GA4 consolidated .xlsb>
"""
import argparse, json, re, os
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument('--report', required=True)
ap.add_argument('--weekly', default='public/creatives-weekly.json')
ap.add_argument('--map', default='config/creative_ad_map.json')
ap.add_argument('--out', default='public/creatives-perf.json')
a = ap.parse_args()

df = pd.read_excel(a.report, sheet_name='OTP GA4 Report', engine='pyxlsb' if a.report.lower().endswith('.xlsb') else 'calamine')
if not a.report.lower().endswith('.xlsb'):  # .xlsx: dates arrive as datetimes; convert to Excel serials like .xlsb
    df['Date'] = (pd.to_datetime(df['Date'], errors='coerce') - pd.Timestamp('1899-12-30')).dt.days
m = df[(df.Channel == 'Meta') & (df.Theme1 == 'Prospecting')].copy()
m['dt'] = pd.to_datetime(pd.to_numeric(m.Date, errors='coerce'), unit='D', origin='1899-12-30')
m = m[m.dt.notna() & m['Ad Name'].notna()]
for c in ['Cost', 'Leads', 'QL', 'QQ-G']:
    m[c] = pd.to_numeric(m[c], errors='coerce').fillna(0)
last = m.dt.max()

norm = lambda s: re.sub(r'[^a-z0-9]', '', str(s).lower().replace('&', 'and'))
def launch(ad):
    t = re.search(r'(\d{8})\D*$', ad)  # tolerates '-Copy', '– Copy', mojibake dashes
    d = pd.to_datetime(t.group(1), format='%d%m%Y', errors='coerce') if t else pd.NaT
    return d
ads = pd.DataFrame({'ad': m['Ad Name'].unique()})
ads['n'] = ads.ad.map(norm)
ads['parts'] = ads.ad.map(lambda s: {norm(x) for x in re.split(r'[_ ]', s) if x})
ads['launch'] = ads.ad.map(launch)
ads['moving'] = ads.parts.map(lambda p: bool(p & {'video', 'gif'}))

manual = json.load(open(a.map)) if os.path.exists(a.map) else {}
weekly = json.load(open(a.weekly))

GENERIC = {'family', 'revamped', 'winter', 'phone', 'mother', 'father', 'morning',
           'light', 'dark', 'whiteboard', 'cartoon', 'payday', 'wedding', 'holiday', 'christmas'}

def match(row, kind):
    since = pd.Timestamp(row['at']).tz_localize(None).normalize() - pd.Timedelta(days=7)
    cand = ads[ads.launch.isna() | (ads.launch >= since)]
    if kind == 'statics':  # a static never takes a video or GIF ad's numbers
        cand = cand[~cand.moving]
    if row['name'] in manual:
        keys = [norm(k) for k in manual[row['name']]]
        return cand[cand.n.map(lambda n: any(k in n for k in keys))].ad.tolist()
    full = norm(row['name'])
    lang = norm(row['lang'])
    hit = cand[cand.n.str.contains(full, regex=False)] if len(full) >= 4 else cand.iloc[0:0]
    if lang and not hit.empty:  # an ad must be in the creative's language (stops English ads matching a regional cut)
        hit = hit[hit.parts.map(lambda p: lang in p)]
    if hit.empty:
        first = norm(re.split(r'[\s_]', row['name'].strip())[0])
        if len(first) >= 4 and first != lang and first not in GENERIC:
            hit = cand[cand.parts.map(lambda p: first in p and lang in p)]
    return hit.ad.tolist()

def totals(d):
    s = {k: float(d[c].sum()) for k, c in [('spend', 'Cost'), ('leads', 'Leads'), ('ql', 'QL'), ('qqg', 'QQ-G')]}
    return {k: round(v) for k, v in s.items()}

out = {'as_of': last.strftime('%Y-%m-%d'), 'source': a.report.split('/')[-1], 'creatives': {}, 'unmatched': []}
start = None

# Same creative logged twice (same name, language and kind): each ad counts once, on the row
# logged last before the ad launched (or the earliest row if all were logged after launch).
found_by, groups = {}, {}
for wk in weekly['weeks']:
    for kind in ('videos', 'statics'):
        for row in wk.get(kind, []):
            key = f"{wk['id']}|{row['name']}"
            found_by[key] = match(row, kind)
            groups.setdefault((kind, norm(row['name']), norm(row['lang'])), []).append((pd.Timestamp(row['at']).tz_localize(None).normalize(), key))
launched = dict(zip(ads.ad, ads.launch))
for g in groups.values():
    if len(g) < 2:
        continue
    g.sort()
    for ad in {x for _, k in g for x in found_by[k]}:
        owners = [(t, k) for t, k in g if ad in found_by[k]]
        before = [k for t, k in owners if pd.notna(launched[ad]) and t <= launched[ad]]
        keep = before[-1] if before else owners[0][1]
        for _, k in owners:
            if k != keep:
                found_by[k].remove(ad)

for wk in weekly['weeks']:
    for kind in ('videos', 'statics'):
        for row in wk.get(kind, []):
            key = f"{wk['id']}|{row['name']}"
            found = found_by[key]
            if not found:
                out['unmatched'].append(key); continue
            d = m[m['Ad Name'].isin(found)]
            first_day = d.dt.min()
            start = first_day if start is None else min(start, first_day)
            r = totals(d)
            r.update(ads=sorted(found), first=first_day.strftime('%Y-%m-%d'))
            out['creatives'][key] = r

# Benchmark: all Meta prospecting over the same period the creatives cover
if start is not None:
    b = totals(m[m.dt >= start])
    b['from'] = start.strftime('%Y-%m-%d')
    out['benchmark'] = b

json.dump(out, open(a.out, 'w'), ensure_ascii=False, indent=1)
print('as of', out['as_of'], '| matched', len(out['creatives']), '| not live / unmatched', len(out['unmatched']))
for k, v in out['creatives'].items():
    cpq = round(v['spend'] / v['qqg']) if v['qqg'] else '-'
    print(f"  {k:45s} spend {v['spend']:>8,} qqg {v['qqg']:>4} cpqqg {cpq}  ({len(v['ads'])} ads)")
if 'benchmark' in out:
    b = out['benchmark']; print('Meta prospecting CPQQG since', b['from'], round(b['spend'] / b['qqg']) if b['qqg'] else '-')
print('unmatched:', ', '.join(k.split('|')[1] for k in out['unmatched']))
