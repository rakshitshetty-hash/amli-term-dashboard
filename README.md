# AMLI Term – daily performance dashboard

A static site with six tabs (Overview, Day on day, Cream audience, Prospecting, Call centre, Payments). Vercel serves `public/`. The first three tabs read `public/data.json`, which `scripts/process.py` rebuilds each day. The Prospecting tab reads `public/prospecting.json`, which `scripts/prospecting.py` builds from the GA4 consolidated report.

## Daily update

1. Drop the day's files in the Drive folder: the unique lead dump (`.xlsb`) and the Direct & D2C sales dump (`.xlsx`).
2. The update pulls the "Term All Channels" tab of the Daily Spends Tracker into `data/spends.csv`, runs:

   ```
   pip install -r requirements.txt
   python3 scripts/process.py \
     --leads <lead dump> --sales <sales dump> \
     --spends data/spends.csv \
     --mapping config/mapping.xlsx --plan config/plan.xlsx \
     --out public/data.json
   ```

3. Commit and push. Vercel redeploys on every push to `main`.

`process.py` prints the as-of date, totals, and any source codes the mapping doesn't cover. Add those to `config/mapping.xlsx` (the Master Tracker mapping) and run it again.

## Prospecting tab update

When a new AMLI GA4 Term Consolidated Report (`.xlsb`) lands, run:

```
python3 scripts/prospecting.py --report <GA4 consolidated .xlsb> --out public/prospecting.json
```

Then commit and push. The tab covers Meta and Google rows with Theme1 = Prospecting and shows CPL (Spend ÷ Leads), QL% (QL ÷ Leads) and CPQQG (Spend ÷ QQ-G), MTD against the same days last month. Creative attributes (format, partner, language, creator type, launch date) are read from the Meta ad naming convention. The "What to do" list is worked out on the page: line items against their channel's CPQQG (Efficient ≤ 0.9×, Expensive ≥ 1.2×), Meta ads with ₹1L+ spend in the last 14 days against the Meta CPQQG (Scale ≤ 0.8×, Pause ≥ 1.5× or no QQ-G).

## Creative results on Reels and Statics

From the same GA4 consolidated report, also run:

```
python3 scripts/creative_perf.py --report <GA4 consolidated .xlsb>
```

It writes `public/creatives-perf.json`: Meta prospecting Cost, QQ-G and CPQQG for each Reels/Statics tracker row, from the creative's first live day to the report date, all its ads (including "-Copy" duplicates) added together. Rows are matched to ad names by name, or by the creator's first name plus language (e.g. "Sayan Debnath" → `TPM_Term_Video_Sayan_…_Bengali_…`); ads launched more than 7 days before the row was logged are ignored. It prints the rows it couldn't match. If a row is live under a different ad name, add it to `config/creative_ad_map.json` as `{"<tracker name>": ["<part of the ad name>"]}` and run again. Cards colour CPQQG against the Meta prospecting CPQQG over the same period (green ≤ 0.9×, red ≥ 1.2× or no QQ-G after ₹10k).

## Call centre tab update

Export the "Call Centre report" Google Sheet as `.xlsx` (File → Download → Microsoft Excel), then run:

```
python3 scripts/callcentre.py --report <Call Centre report .xlsx> --out public/callcentre.json
```

Then commit and push. The tab compares each day with the median of the 7 days before it, for each segment (Overall, Top Funnel, SEM Core, Vernac, Bottom Funnel, Affiliate). Ready time = login − not-ready; true utilisation = (talk + dial) ÷ ready time; idle rate = idle ÷ ready time; connects per agent = calls per agent × Connect%. Undialled = leads still open with no dial; closed, no dial = leads closed with no dial. Flags fire on: calls per agent under 70% of usual with normal logins and idle up 8+ pts (system issue), agents down 15%+, undialled 5%+, closed with no dial 15%+, idle 25%+, Connect% down 1.5+ pts, wrap per connected call up 30%+. The findings cards are text written on 13 Nov from the 14 Oct – 12 Nov report and don't update.

## Payments tab update

Export the "Payment Report" Google Sheet as `.xlsx`, then run:

```
python3 scripts/payments.py --report <Payment Report .xlsx> --out public/payments.json
```

Then commit and push. Successful payments = transactions × success %, and the same for each method. "Other" = Overall minus Core, PR and SEO. A segment's day is marked incomplete when its transactions are under 30% of its 7-day median. The Yesterday section also reads the call-centre data, so refresh `callcentre.json` on the same day to explain volume drops.

## Monthly update

Replace `config/plan.xlsx` with the new month's media plan. It must keep the "FInal" sheet with a `Mon'YY Plan` block whose header row names the Cost, CPL, Leads, NOP and AFYP columns, plus the "DOD" and "QL DOD" sheets.

## Rules the numbers follow

- Leads are dated by CRM lead creation date. Sales and APE are dated by payment date.
- Source codes map to line items through `config/mapping.xlsx`. `config/overrides.json` moves NewBlank7 into Brand.
- Daily and month-to-date targets follow the plan's daily curves: QL for leads, NOP for sales, APE for APE.
- Spend targets come from the plan's Cost column, spread over days on the QL curve, so a day's target spend = its target leads × the plan CPL. Cost pacing = spend ÷ target spend.
- Cream = income 10L+, salaried and graduate & above. The Cream tab compares each line item with its all-time best day, stored in `config/cream_benchmark.json`. Rebuild it from a new best month with `python3 scripts/benchmark.py --leads <dump> --mapping config/mapping.xlsx`; the raw dump is not kept in the repo.

## Vercel settings

Framework preset: Other. Build command: none. Output directory: `public` (set in `vercel.json`).

## Creatives received page (`/creatives`)

A separate client-facing page, `public/creatives/index.html`, counting creatives received each month from the "Term - HM (Int)" tab of the "Creative Repository Dashboard - AMLI x HM" sheet: Static (Branded / Non-Branded HM AI) and Video (Annual Deal Influencers / Non-Annual Deal Influencers / Nano / Branded). Months follow the sheet's Month column.

- **Sync:** `apps-script/creatives/Code.gs` runs as a Google Apps Script under a HiveMinds login (public web apps are blocked on the Workspace). `syncToGitHub` reads the sheet and commits counts only (no ad names or links) to `public/creatives.json` when they change and at least once a day; `setupSchedule` runs it daily around 6 am and 6 pm IST. It needs a GitHub fine-grained token (this repo, Contents: read and write) saved as the `GITHUB_TOKEN` script property. Each commit redeploys Vercel.
- The page reads `public/creatives.json`; Refresh reloads it. `API_URL` in the page stays empty unless the script is ever published as a public web app.
- Classification rules (annual-deal list, Nano face types, HM AI tag) sit at the top of `Code.gs`.

## Static insights (`/static-insights/`)

A learning loop for statics: score every static before launch, record the call, grade it after launch, and re-test the hypotheses on every report. Data: Meta prospecting from the GA4 Term Consolidated Report, True to Value test campaigns (name contains `TTV`) excluded.

**Daily routine** (attach the day's report in chat and say "daily static update"):

```
R=/mnt/user-data/uploads/<report>.xlsb
python3 scripts/prospecting.py --report $R --out public/prospecting.json
python3 scripts/creative_perf.py --report $R
python3 scripts/static_insights.py --report $R
git add public data && git commit -m "Daily static update" && git -c push.negotiate=true push origin main
```

Then:
1. Code any statics the script lists as "needs coding": open the creative from Drive and add an entry to `data/static_model/features.json` (seven features, 0–2, plus a one-line note). Code them **before** looking at their results.
2. Read the hypothesis results and the changes printed by the script, and report them.
3. Only change `data/static_model/model.json` when graded predictions show a pattern, never to fit one static. Bump the version and add a changelog line. Old predictions keep the version they were made with.

**The learner** (`scripts/static_learn.py`, run by `static_insights.py`): refits on every report from all live statics, starting from the `model.json` weights as its first belief. It gives each unlaunched static a chance of scaling and of beating its campaign, refreshed on every report and frozen at launch. It takes over a call only after 10 frozen calls are graded at 14 days and it beats both the current score and the base rate; it hands back if it falls behind. Cost is only graded at ₹20k+ spend; scale is graded at any spend.

**Files**
- `data/static_model/learner_calls.json`: the learner's calls. Never edit a frozen one.
- `data/static_model/learner_log.json`: one entry per report with beliefs and accuracy, so learning can be tracked.
- `data/static_model/model.json`: weights, call thresholds, calibration, changelog.
- `data/static_model/features.json`: feature codes per static (judgement, by eye).
- `data/static_model/hypotheses.json`: hypotheses and their tests.
- `data/static_model/predictions.json`: append-only log of calls. Never edit a call after it's made.
- `data/static_model/history/<date>.json`: daily snapshot for day-to-day changes.
- `public/static-insights.json`: everything the page shows.
