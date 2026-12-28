"""The learner behind Static insights. static_insights.py calls run() on every report.

It starts from the current model.json weights as its prior belief and refits from scratch on
every live static each time, so each report's results move the weights. No separate tests are
needed: it learns only from creatives that go live.

Two targets
  efficient  cost per QQ-G at or below the static's own campaigns (first 14 days)
             Bayesian linear regression on log(QQ-G won / QQ-G expected at the campaign's cost).
             Few QQ-G = noisy = low weight. Needs MIN_SPEND to count at all.
  scale      1L+ in some 7-day window inside the first 14 days. Bayesian logistic regression.
             Counted at any spend, because getting no budget IS the outcome.

Honesty rules
  * A not-yet-live static's call is refreshed on every report and freezes when it goes live
    (data/static_model/learner_calls.json). Only frozen calls count toward taking over.
  * The learner replaces model.json's calls for a target only after TAKEOVER_N frozen calls are
    graded at 14 days and it beats both the current model and the plain base rate (Brier score).
    If it later falls behind either one, the calls go back.
  * The replay re-runs history: each static is predicted using only results up to the day before
    it launched. It is a check, not a track record: December's first statics were coded after
    some results were known, and it uses today's campaign benchmarks.
"""
import json, os
import numpy as np
import pandas as pd

MIN_SPEND, SCALE, WINDOW = 20000, 100000, 14
TAKEOVER_N = 10
A = 2.0                               # QQ-G of shrinkage toward "same as campaign"
SD_FEAT, SD_INT = 0.25, 0.30          # how far results may move a cost belief
SLOPE_SCALE, SD_FEAT_S, SD_INT_S = 5.0, 1.0, 1.5
TAUS = (0.15, 0.25, 0.35, 0.5, 0.7)   # creative-to-creative spread, picked by evidence
rng_x, rng_w = np.polynomial.hermite_e.hermegauss(21)
rng_w = rng_w / rng_w.sum()
sig = lambda t: 1 / (1 + np.exp(-np.clip(t, -30, 30)))

def phi(z):
    from math import erf
    return 0.5 * (1 + erf(z / 2 ** 0.5))

def label(r, asof):
    """What was known about a live static at the end of `asof`."""
    if not r['live'] or r['features'] is None:
        return None
    n = (asof - pd.Timestamp(r['first'])).days + 1
    if n < 1:
        return None
    n14 = min(n, WINDOW)
    sp, q = np.array(r['daily']['spend'][:n14], float), float(sum(r['daily']['qqg'][:n14]))
    peak = max((sp[i:i + 7].sum() for i in range(max(1, len(sp) - 6))), default=0)
    out = dict(days=n, spend=float(sp.sum()), qqg=q, scaled=bool(peak >= SCALE))
    out['scale_known'] = out['scaled'] or n >= 7
    out['cost_known'] = out['spend'] >= MIN_SPEND and bool(r['bench'].get('cp'))
    if out['cost_known']:
        e = out['spend'] / r['bench']['cp']
        out.update(eff=q >= e, y=float(np.log((q + A) / (e + A))), v=1 / (q + A))
    return out

class Learner:
    def __init__(self, model):
        self.W, self.th = model['weights'], model['thresholds']
        self.K = list(self.W)
        w = np.array([self.W[k] for k in self.K], float) / 100
        self.m0 = np.r_[-self.th['efficient'] / 100, w]
        self.S0 = np.diag(np.r_[SD_INT, [SD_FEAT] * len(w)] ** 2)
        self.b0 = np.r_[-SLOPE_SCALE * self.th['scale'] / 100, SLOPE_SCALE * w]
        self.P0 = np.diag(1 / np.r_[SD_INT_S, [SD_FEAT_S] * len(w)] ** 2)
        self.reset()

    def reset(self):
        self.m, self.S, self.tau = self.m0, self.S0, 0.35
        self.b, self.B, self.n_cost, self.n_scale = self.b0, np.linalg.inv(self.P0), 0, 0

    def x(self, f):
        return np.r_[1.0, [f[k] / 2 for k in self.K]]

    def fit(self, rows, asof):
        self.reset()
        L = [(self.x(r['features']), l) for r in rows if (l := label(r, asof))]
        c = [(x, l['y'], l['v']) for x, l in L if l['cost_known']]
        if c:
            X, y, v = np.array([i[0] for i in c]), np.array([i[1] for i in c]), np.array([i[2] for i in c])
            best = None
            for t in TAUS:
                N = np.diag(v + t * t); C = X @ self.S0 @ X.T + N; d = y - X @ self.m0
                ev = -0.5 * (d @ np.linalg.solve(C, d) + np.linalg.slogdet(C)[1])
                if best is None or ev > best[0]:
                    G = self.S0 @ X.T @ np.linalg.inv(C)
                    best = (ev, t, self.m0 + G @ d, self.S0 - G @ X @ self.S0)
            _, self.tau, self.m, self.S = best
            self.n_cost = len(c)
        s = [(x, l['scaled']) for x, l in L if l['scale_known']]
        if s:
            X, y = np.array([i[0] for i in s]), np.array([i[1] for i in s], float)
            b = self.b0.copy()
            for _ in range(60):
                p = sig(X @ b)
                H = X.T @ (X * (p * (1 - p))[:, None]) + self.P0
                step = np.linalg.solve(H, X.T @ (y - p) - self.P0 @ (b - self.b0))
                b = b + np.clip(step, -1, 1)
                if np.abs(step).max() < 1e-8:
                    break
            p = sig(X @ b)
            self.b, self.B = b, np.linalg.inv(X.T @ (X * (p * (1 - p))[:, None]) + self.P0)
            self.n_scale = len(s)
        return self

    def predict(self, f):
        x = self.x(f)
        mu, sd = x @ self.m, (x @ self.S @ x + self.tau ** 2) ** 0.5
        ms, ss = x @ self.b, (x @ self.B @ x) ** 0.5
        # cost vs campaign, 80% range; 1.2 = 20% dearer
        return dict(p_eff=round(phi(mu / sd), 3), p_scale=round(float((sig(ms + ss * rng_x) * rng_w).sum()), 3),
                    cost=[round(float(np.exp(-(mu + z * sd))), 2) for z in (1.2816, 0, -1.2816)])

    def beliefs(self):
        out = []
        for i, k in enumerate(self.K, 1):
            m, s = float(self.m[i]), float(self.S[i, i] ** 0.5)
            ms, ss = float(self.b[i]), float(self.B[i, i] ** 0.5)
            out.append(dict(trait=k, cost_start=round(float(np.exp(-self.m0[i]) - 1), 3), cost_now=round(float(np.exp(-m) - 1), 3),
                            cost_lo=round(float(np.exp(-(m + 1.2816 * s)) - 1), 3), cost_hi=round(float(np.exp(-(m - 1.2816 * s)) - 1), 3),
                            sure_cheaper=round(phi(m / s), 2), scale_start=round(float(self.b0[i]), 2), scale_now=round(ms, 2),
                            sure_scale=round(phi(ms / ss), 2)))
        return out

def base_rates(rows, asof):
    """Share of statics known so far that scaled / beat their campaign (with a 1-in-2 starting guess)."""
    L = [l for r in rows if (l := label(r, asof))]
    s = [l['scaled'] for l in L if l['scale_known']]; e = [l['eff'] for l in L if l['cost_known']]
    return dict(p_eff=round((sum(e) + 1) / (len(e) + 2), 3), p_scale=round((sum(s) + 1) / (len(s) + 2), 3))

def compare(items):
    """items: [(calls {learner, v1, base}, outcome label)] -> right calls and Brier score per target."""
    out = {}
    for tgt, p, known, truth in (('scale', 'p_scale', 'scale_known', 'scaled'), ('efficient', 'p_eff', 'cost_known', 'eff')):
        g = [(c, l[truth]) for c, l in items if l[known]]
        d = dict(n=len(g), yes=sum(t for _, t in g))
        if g:
            for who in ('learner', 'v1', 'base'):
                q = [(c[who][p], t) for c, t in g]
                d[who] = dict(right=sum((a >= 0.5) == t for a, t in q), brier=round(float(np.mean([(a - t) ** 2 for a, t in q])), 3))
        out[tgt] = d
    return out

def run(rows, model, last, folder):
    coded = [r for r in rows if r['features']]
    lr, prior = Learner(model), Learner(model)
    # replay
    items = []
    for r in coded:
        l = label(r, last)
        if not l:
            continue
        d = pd.Timestamp(r['first']) - pd.Timedelta(days=1)
        lr.fit([o for o in coded if o is not r], d)
        items.append((dict(learner=lr.predict(r['features']), v1=prior.predict(r['features']), base=base_rates(coded, d)), l))
    replay = compare(items)
    # today's fit, and calls that freeze at launch
    lr.fit(coded, last)
    path = os.path.join(folder, 'learner_calls.json')
    calls = json.load(open(path)) if os.path.exists(path) else {}
    today, base = last.strftime('%Y-%m-%d'), base_rates(coded, last)
    for r in coded:
        c = calls.get(r['key'])
        if r['live']:
            if c and not c.get('frozen'):
                if c['made'] < r['first']:
                    c['frozen'] = r['first']
                else:
                    del calls[r['key']]  # matched to its ad late: the call came after launch, so it can't count
        elif not (c and c.get('frozen')):
            calls[r['key']] = dict(name=r['name'], made=today, model=model['version'], learned_from=lr.n_scale, frozen=None,
                                   learner=lr.predict(r['features']), v1=prior.predict(r['features']), base=base)
    json.dump(calls, open(path, 'w'), indent=1, ensure_ascii=False)
    byk = {r['key']: r for r in coded}
    done = [(c, label(byk[k], last)) for k, c in calls.items() if c['frozen'] and k in byk and byk[k]['live']]
    record = compare([(c, l) for c, l in done if l and l['days'] >= WINDOW])
    lead = {}
    for t, d in record.items():
        ok = d['n'] >= TAKEOVER_N and d['learner']['brier'] < min(d['v1']['brier'], d['base']['brier'])
        lead[t] = 'learner' if ok else model['version']
    b = lr.beliefs()
    # one line per report, so the page can show learning over time
    path = os.path.join(folder, 'learner_log.json')
    log = [x for x in (json.load(open(path)) if os.path.exists(path) else []) if x['date'] != today]
    log.append(dict(date=today, n_cost=lr.n_cost, n_scale=lr.n_scale, tau=lr.tau, lead=lead, replay=replay, record=record,
                    beliefs={x['trait']: [x['cost_now'], x['scale_now']] for x in b}))
    log.sort(key=lambda x: x['date'])
    json.dump(log, open(path, 'w'), indent=1, ensure_ascii=False)
    return dict(n_cost=lr.n_cost, n_scale=lr.n_scale, beliefs=b, replay=replay, record=record, lead=lead, base=base,
                takeover_n=TAKEOVER_N, min_spend=MIN_SPEND, frozen=len(done), log=log,
                calls={k: dict(c['learner'], frozen=c['frozen']) for k, c in calls.items()})

HIGH_N = 30  # graded calls before confidence can be High (30 calls still leave about +/-15 points)

def update(rows, learner, last):
    """Short learning update for the daily report: learned, confidence, time needed."""
    log = learner['log']; prev = log[-2] if len(log) > 1 else None
    firsts = [pd.Timestamp(r['first']) for r in rows if r['live'] and r['features']]
    pace = sum(last - pd.Timedelta(days=13) <= f <= last for f in firsts) / 2  # launches a week, last 14 days
    locked = sorted(pd.Timestamp(c['frozen']) for c in learner['calls'].values() if c['frozen'])
    def eta(n):
        """Data date on which n locked calls have 14 days of results, at the current launch pace."""
        if len(locked) >= n:
            return (locked[n - 1] + pd.Timedelta(days=WINDOW - 1)).strftime('%Y-%m-%d')
        if not pace:
            return None
        return (last + pd.Timedelta(days=int(np.ceil((n - len(locked)) / pace * 7)) + WINDOW - 1)).strftime('%Y-%m-%d')
    conf = {}
    for t, d in learner['record'].items():
        n = d['n']
        win = bool(n) and d['learner']['brier'] < min(d['v1']['brier'], d['base']['brier'])
        acc = d['learner']['right'] / n if n else None
        conf[t] = dict(level='High' if win and n >= HIGH_N and acc >= .8 else 'Medium' if win and n >= TAKEOVER_N else 'Low',
                       graded=n, right=d['learner']['right'] if n else 0, always_no=n - d['yes'])
    moved = [dict(trait=b['trait'], was=prev['beliefs'][b['trait']][0], now=b['cost_now']) for b in learner['beliefs']
             if prev and abs(prev['beliefs'][b['trait']][0] - b['cost_now']) >= .03]
    return dict(learned=dict(cost=learner['n_cost'], scale=learner['n_scale'],
                             new_cost=learner['n_cost'] - prev['n_cost'] if prev else None,
                             new_scale=learner['n_scale'] - prev['n_scale'] if prev else None,
                             clear_cost=[b['trait'] for b in learner['beliefs'] if b['sure_cheaper'] >= .95 or b['sure_cheaper'] <= .05],
                             clear_scale=[b['trait'] for b in learner['beliefs'] if b['sure_scale'] >= .95 or b['sure_scale'] <= .05], moved=moved),
                confidence=conf, time=dict(launches_per_week=pace, locked=len(locked), first_check=eta(TAKEOVER_N), high_possible=eta(HIGH_N)))
