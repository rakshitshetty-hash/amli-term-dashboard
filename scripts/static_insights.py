"""Daily static insights: scores, predictions and hypothesis checks for the Statics on the
Creatives page. Run after creative_perf.py, with the same GA4 report:

    python3 scripts/creative_perf.py   --report <GA4 consolidated .xlsb>
    python3 scripts/static_insights.py --report <GA4 consolidated .xlsb>

Inputs
  public/creatives-weekly.json         tracker statics (name, language, owner)
  public/creatives-perf.json           which Meta ads belong to each static
  data/static_model/model.json         score weights and call thresholds (versioned)
  data/static_model/features.json      feature codes per static (coded by eye from the creative)
  data/static_model/hypotheses.json    hypotheses tested every run
  data/static_model/predictions.json   predictions log (created on first run, append-only)

Outputs
  public/static-insights.json          everything the /static-insights page shows
  data/static_model/history/<date>.json  daily snapshot, so changes can be compared day to day

Rules
  * Meta prospecting only; True to Value test campaigns (name contains TTV) are excluded.
  * Every static is compared with the statics in the campaigns it ran in, weighted by its spend.
  * A prediction is written once, the first time a static is scored, and never edited.
    Only calls made before launch count toward accuracy; calls on statics already live
    (under 7 days) are shown but kept out of the accuracy rate.
    It is graded at day 14 (interim read at day 7).
  * Statics with no feature codes are listed as "needs coding" and get no score.
"""
import argparse, json, os, re, datetime as dt
import numpy as np, pandas as pd
import static_learn

ap = argparse.ArgumentParser()
ap.add_argument('--report', required=True)
ap.add_argument('--root', default='.')
a = ap.parse_args()
R = lambda *p: os.path.join(a.root, *p)
M = R('data', 'static_model')

model = json.load(open(R(M, 'model.json')))
feats = json.load(open(R(M, 'features.json')))
hyps = json.load(open(R(M, 'hypotheses.json')))
pred_path = R(M, 'predictions.json')
preds = json.load(open(pred_path)) if os.path.exists(pred_path) else []
weekly = json.load(open(R('public', 'creatives-weekly.json')))
perf = json.load(open(R('public', 'creatives-perf.json')))['creatives']

# ---- report -------------------------------------------------------------------------
xlsb = a.report.lower().endswith('.xlsb')
df = pd.read_excel(a.report, sheet_name='OTP GA4 Report', engine='pyxlsb' if xlsb else 'calamine')
if not xlsb:
    df['Date'] = (pd.to_datetime(df['Date'], errors='coerce') - pd.Timestamp('1899-12-30')).dt.days
m = df[(df.Channel == 'Meta') & (df.Theme1 == 'Prospecting')].copy()
m['dt'] = pd.to_datetime(pd.to_numeric(m.Date, errors='coerce'), unit='D', origin='1899-12-30')
m = m[m.dt.notna() & m['Ad Name'].notna()]
m = m[~m.Campaign.astype(str).str.contains('TTV')]
COLS = ['Impressions', 'Clicks', 'Sessions', 'Leads', 'QL', 'Quote', 'QQ-G', 'Cost']
for c in COLS:
    m[c] = pd.to_numeric(m[c], errors='coerce').fillna(0).astype(float)
last = m.dt.max()
m['is_static'] = m['Ad Type'].astype(str).str.lower().eq('static') | m['Ad Name'].str.contains('_Static_', case=False)
since = pd.Timestamp('2026-11-30')
st = m[m.is_static & (m.dt >= since)]

def rates(s):
    d = lambda x, y: float(x / y) if y else None
    return dict(cpm=d(1000 * s.Cost, s.Impressions), ctr=d(100 * s.Clicks, s.Impressions),
                land=d(100 * s.Sessions, s.Clicks), s2l=d(100 * s.Leads, s.Sessions),
                l2ql=d(100 * s.QL, s.Leads), ql2q=d(100 * s.Quote, s.QL), q2g=d(100 * s['QQ-G'], s.Quote),
                cp=d(s.Cost, s['QQ-G']))

camp = {k: rates(g[COLS].sum()) for k, g in st.groupby('Campaign')}
allb = rates(st[COLS].sum())

W = model['weights']
def score(f):
    return round(sum(W[k] * f.get(k, 0) / 2 for k in W))

# ---- per static -----------------------------------------------------------------------
rows = []
for wk in weekly['weeks']:
    for s in wk.get('statics', []):
        key = f"{wk['id']}|{s['name']}"
        f = feats.get(key)
        r = dict(key=key, name=s['name'], lang=s.get('lang'), owner=s.get('owner'), week=wk['id'],
                 score=score(f) if f else None, features={k: f[k] for k in W} if f else None,
                 fmt=f.get('fmt') if f else None, note=f.get('note') if f else None, live=False)
        p = perf.get(key)
        if p:
            d = m[m['Ad Name'].isin(p['ads']) & (m.dt >= since)]
            if d.Cost.sum() > 0:
                t = d.groupby('dt')[COLS].sum()
                f0 = t.index.min(); idx = pd.date_range(f0, max(last, f0 + pd.Timedelta(days=6)))
                t = t.reindex(idx).fillna(0)
                w7 = t[['Cost', 'QQ-G']].rolling(7, min_periods=7).sum()
                big = w7[w7.Cost >= 100000]
                cp7 = big.Cost / big['QQ-G'].replace(0, np.nan)
                g = d.groupby('Campaign')[COLS].sum(); wt = g.Cost / g.Cost.sum()
                bm = {k: float(sum(wt[c] * (camp[c][k] or 0) for c in g.index)) for k in allb}
                S = d[COLS].sum(); fr = rates(S)
                days = (last - f0).days + 1
                hit = bool((cp7 <= 4100).any())
                outcome = ('hit' if hit else 'scaledexp' if len(big) else 'early' if days < 7
                           else 'starved' if fr['cp'] and bm['cp'] and fr['cp'] <= bm['cp'] else 'expensive')
                q = int(S['QQ-G'])
                r.update(live=True, first=f0.strftime('%Y-%m-%d'), days=days, spend=round(S.Cost), qqg=q,
                         leads=int(S.Leads), funnel={k: (round(v, 2) if v is not None else None) for k, v in fr.items()},
                         bench={k: round(v, 2) for k, v in bm.items()},
                         cost_idx=round(bm['cp'] / fr['cp'], 2) if fr['cp'] else None,
                         peak7=round(float(w7.Cost.max())) if w7.Cost.notna().any() else round(S.Cost),
                         best7=int(cp7.min()) if len(cp7) else None, outcome=outcome,
                         conf='High' if q >= 50 else 'Medium' if q >= 15 else 'Low',
                         daily=dict(d=[x.strftime('%d %b') for x in t.index], spend=[round(x) for x in t.Cost],
                                    qqg=[int(x) for x in t['QQ-G']]))
        rows.append(r)

# ---- predictions: write once, grade later -------------------------------------------------
today = last.strftime('%Y-%m-%d')
have = {p['key'] for p in preds}
for r in rows:
    if r['score'] is None or r['key'] in have:
        continue
    if r['live'] and r['days'] >= 7:
        continue  # already decided; a prediction now would not be a prediction
    preds.append(dict(key=r['key'], name=r['name'], made=today, model=model['version'], score=r['score'],
                      scale=r['score'] >= model['thresholds']['scale'],
                      efficient=r['score'] >= model['thresholds']['efficient'],
                      live_at_call=r['live'], days_at_call=r.get('days', 0)))
byk = {r['key']: r for r in rows}
for p in preds:
    r = byk.get(p['key'])
    p.pop('actual', None)
    if not r or not r['live']:
        p['state'] = 'waiting'
        continue
    window = [x for x in range(len(r['daily']['spend']))][:14]
    sp = pd.Series(r['daily']['spend'][:14]).rolling(7, min_periods=7).sum()
    scaled = bool((sp >= 100000).any())
    eff = r['cost_idx'] is not None and r['cost_idx'] >= 1
    p['state'] = 'graded' if r['days'] >= 14 else 'interim' if r['days'] >= 7 else 'running'
    # Too little spend says nothing about cost. It still counts for scale: no budget is the outcome.
    p['actual'] = dict(scale=scaled, efficient=eff if r['spend'] >= static_learn.MIN_SPEND else None, days=r['days'], qqg=r['qqg'])
json.dump(preds, open(pred_path, 'w'), indent=1, ensure_ascii=False)

def acc(state):
    g = [p for p in preds if p['state'] in state and not p['live_at_call']]
    n = len(g)
    if not n:
        return dict(n=0)
    e = [p for p in g if p['actual']['efficient'] is not None]
    return dict(n=n, scale=sum(p['scale'] == p['actual']['scale'] for p in g), scale_no=sum(not p['actual']['scale'] for p in g),
                n_eff=len(e), efficient=sum(p['efficient'] == p['actual']['efficient'] for p in e),
                eff_no=sum(not p['actual']['efficient'] for p in e))

# ---- hypotheses ---------------------------------------------------------------------------
L = [r for r in rows if r['live'] and r['spend'] >= 20000 and r['funnel']['ctr'] is not None]
def rel(r, k):
    b = r['bench'].get(k)
    return r['funnel'][k] / b if b and r['funnel'][k] is not None else None

def ev(h):
    t = h['test']
    if t == 'placement':
        g = [r for r in L if rel(r, 'cpm') is not None and rel(r, 'cpm') < 0.5 and rel(r, 'land') is not None]
        ok = [r for r in g if rel(r, 'land') < 0.8]
        if len(g) < 4:
            return 'testing', f'{len(g)} statics under half their campaign CPM so far; need 4.'
        share = len(ok) / len(g)
        no = [r for r in g if r not in ok]
        return ('holding' if share >= 0.75 else 'broken'), f'{len(ok)} of {len(g)} cheap-placement statics land under 80% of their campaign ({", ".join(r["name"] for r in ok)}). Not: {", ".join(r["name"] for r in no) or "none"}.'
    if t == 'copies':
        g = [r for r in rows if r['live'] and r['features'] and r['features']['distinct'] == 0 and r['days'] >= 7]
        bad = [r for r in g if r['peak7'] >= 100000]
        if len(g) < 3:
            return 'testing', f'{len(g)} copies past 7 days; need 3.'
        return ('broken' if bad else 'holding'), (f'{len(bad)} of {len(g)} copies reached ₹1L in a week: ' + ', '.join(r['name'] for r in bad)) if bad else f'None of {len(g)} copies reached ₹1L in a week.'
    if t == 'faces':
        a2 = [rel(r, 'ctr') for r in L if r['features'] and r['features']['face'] == 2]
        a0 = [rel(r, 'ctr') for r in L if r['features'] and r['features']['face'] == 0]
        if len(a2) < 3 or len(a0) < 3:
            return 'testing', f'{len(a2)} with real faces, {len(a0)} without; need 3 each with ₹20k+.'
        x, y = np.median(a2), np.median(a0)
        return ('holding' if x > y else 'broken'), f'Median CTR vs campaign: {x:.2f}× with real faces ({len(a2)}), {y:.2f}× without ({len(a0)}).'
    if t == 'trigger':
        a2 = [r['funnel']['ctr'] for r in L if r['features'] and r['features']['trigger'] == 2]
        a1 = [r['funnel']['ctr'] for r in L if r['features'] and r['features']['trigger'] == 1]
        if len(a2) < 3 or len(a1) < 3:
            return 'testing', f'{len(a2)} show the deadline, {len(a1)} only state it; need 3 each with ₹20k+.'
        x, y = np.median(a2), np.median(a1)
        return ('holding' if x > y else 'broken'), f'Median CTR {x:.2f}% when the deadline is shown ({len(a2)}), {y:.2f}% when only stated ({len(a1)}).'
    if t == 'postform':
        g = [(rel(r, 'cpm'), rel(r, 'l2ql')) for r in L if r['leads'] >= 40 and rel(r, 'cpm') and rel(r, 'l2ql')]
        if len(g) < 8:
            return 'testing', f'{len(g)} statics with 40+ leads; need 8.'
        c = float(np.corrcoef([x for x, _ in g], [y for _, y in g])[0, 1])
        return ('holding' if abs(c) < 0.3 else 'broken'), f'Correlation between placement price and lead → qualified: {c:.2f} across {len(g)} statics.'
    if t == 'score':
        g = [r for r in rows if r['live'] and r['score'] is not None and r['qqg'] >= 15 and r['cost_idx']]
        if len(g) < 6:
            return 'testing', f'{len(g)} scored statics with 15+ QQ-G; need 6.'
        s = pd.Series([r['score'] for r in g]).corr(pd.Series([r['cost_idx'] for r in g]), method='spearman')
        return ('holding' if s >= 0.3 else 'broken'), f'Spearman {s:.2f} between score and cost vs campaign across {len(g)} statics.'
    return 'testing', ''

prev = {}
hist_dir = R(M, 'history')
past = sorted(f for f in os.listdir(hist_dir) if f.endswith('.json') and f[:-5] < today) if os.path.isdir(hist_dir) else []
if past:
    old = json.load(open(os.path.join(hist_dir, past[-1])))
    prev = dict(date=old['as_of'], outcomes={r['key']: r.get('outcome') for r in old['statics']},
                hyps={h['id']: h['status'] for h in old['hypotheses']})
for h in hyps:
    h['status'], h['evidence'] = ev(h)
    h['was'] = prev.get('hyps', {}).get(h['id'])

changes = []
if not prev:
    rows_for_change = []
else:
    rows_for_change = rows
for r in rows_for_change:
    o = prev.get('outcomes', {}).get(r['key'], 'not live')
    if r.get('outcome') and o != r['outcome']:
        changes.append(dict(name=r['name'], was=o or 'not live', now=r['outcome']))

learner = static_learn.run(rows, model, last, M)
learner['update'] = static_learn.update(rows, learner, last)

out = dict(as_of=today, source=a.report.split('/')[-1], generated=dt.datetime.now().strftime('%Y-%m-%d %H:%M'),
           model=model, benchmark={k: (round(v, 2) if v else None) for k, v in allb.items()},
           statics=rows, predictions=preds, accuracy=dict(graded=acc({'graded'}), interim=acc({'interim', 'graded'})),
           hypotheses=hyps, changes=changes, learner=learner, previous=prev.get('date'))
json.dump(out, open(R('public', 'static-insights.json'), 'w'), ensure_ascii=False, indent=1)
os.makedirs(hist_dir, exist_ok=True)
snap = dict(as_of=today, statics=[{k: r.get(k) for k in ('key', 'name', 'live', 'spend', 'qqg', 'outcome', 'score', 'cost_idx', 'peak7')} for r in rows],
            hypotheses=[{k: h[k] for k in ('id', 'status', 'evidence')} for h in hyps])
json.dump(snap, open(os.path.join(hist_dir, today + '.json'), 'w'), ensure_ascii=False, indent=1)

print('as of', today, '| statics', len(rows), '| live', sum(r['live'] for r in rows),
      '| scored', sum(r['score'] is not None for r in rows), '| needs coding', sum(r['score'] is None for r in rows))
print('predictions', len(preds), '| states', pd.Series([p['state'] for p in preds]).value_counts().to_dict())
for h in hyps:
    print(f"  {h['id']} {h['status']:8s} {h['evidence']}")
for c in changes:
    print('  change:', c)

print('LEARNER from', learner['n_cost'], 'cost and', learner['n_scale'], 'scale results | leading:', learner['lead'], '| frozen calls', learner['frozen'])
for t in ('scale', 'efficient'):
    print('  replay', t, learner['replay'][t]); print('  record', t, learner['record'][t])
for b in learner['beliefs']:
    print('  ', b)
print('LEARNING UPDATE', json.dumps(learner['update'], ensure_ascii=False))
