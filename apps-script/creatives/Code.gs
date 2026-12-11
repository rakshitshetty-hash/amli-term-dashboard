/**
 * AMLI x HiveMinds — Creative Received Dashboard: data endpoint
 *
 * Reads the "Term - HM (Int)" tab of "Creative Repository Dashboard - AMLI x HM"
 * and returns ONLY aggregated counts (no ad names, scripts or links leave the sheet).
 *
 * Setup: add GITHUB_TOKEN in Project Settings > Script properties, run syncToGitHub once,
 * then run setupSchedule once (syncs daily at 6 am and 6 pm IST). The dashboard reads public/creatives.json.
 *
 * The same run also adds new "Term - Brand" rows to the Reels / Statics tabs (public/creatives-weekly.json):
 * each new row's Drive folder is opened, the 9:16 file is used for videos and every image for statics.
 * Feedback scores and Cost / CPQQG are not touched here.
 */

const SHEET_ID = '1-CN2Aits9NzmOOY032SRjVQX_qfm62a2_L8KlA9bzVo';
const TAB_NAME = 'Term - HM (Int)';
const FIRST_DATA_ROW = 4;            // rows 1-3 are headers

// ---- Classification rules (edit here) ----
const ANNUAL_DEAL = ['kpbusiness', 'angelinvestment', 'moneypurse', 'marathibrothers',
                     'easyhaifinance', 'easyfinance', 'anujpaul', 'aswinonfinance'];
const NANO_FACE_TYPES = ['nano', 'hminfluencerugc', 'geoads'];
const NON_BRANDED_STATIC_FACE_TYPES = ['hmai'];   // HmAIBrand counts as Branded

// Column positions (0-based, A = 0); buildData_ re-finds them by header each run
const COL = { owner: 0, type: 2, name: 3, face: 8, month: 15 };

const MONTHS = ['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'];
const MONTH_NAMES = ['January','February','March','April','May','June','July',
                     'August','September','October','November','December'];

// ---- GitHub sync (the dashboard reads public/creatives.json from this repo) ----
const GH_REPO = 'rakshitshetty-hash/amli-term-dashboard';
const GH_PATH = 'public/creatives.json';
const GH_BRANCH = 'main';
const SYNC_HOURS = [6, 18];   // 6 am and 6 pm, in the project's time zone (set it to Asia/Kolkata)

/** Scheduled entry point: counts first, then Reels / Statics. */
function syncToGitHub() {
  ScriptApp.requireAllScopes(ScriptApp.AuthMode.FULL);   // asks again if Drive access wasn't ticked
  syncCounts_();
  syncWeekly();
}

/** Reads the sheet and pushes counts to GitHub when they change (and once a day). */
function syncCounts_() {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('Add GITHUB_TOKEN under Project Settings > Script properties');
  const data = buildData_();
  const today = Utilities.formatDate(new Date(), 'Asia/Kolkata', 'yyyy-MM-dd');
  const url = 'https://api.github.com/repos/' + GH_REPO + '/contents/' + GH_PATH;
  const headers = { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' };

  let sha = null, old = null;
  const cur = UrlFetchApp.fetch(url + '?ref=' + GH_BRANCH, { headers: headers, muteHttpExceptions: true });
  if (cur.getResponseCode() === 200) {
    const j = JSON.parse(cur.getContentText());
    sha = j.sha;
    try {
      old = JSON.parse(Utilities.newBlob(Utilities.base64Decode(j.content.replace(/\n/g, ''))).getDataAsString());
    } catch (e) { old = null; }
  }
  if (old && old.syncDate === today && JSON.stringify(old.months) === JSON.stringify(data.months)) {
    Logger.log('No change since last sync');
    return;
  }
  data.syncDate = today;
  const body = {
    message: 'Update creatives received counts',
    content: Utilities.base64Encode(JSON.stringify(data, null, 1), Utilities.Charset.UTF_8),
    branch: GH_BRANCH
  };
  if (sha) body.sha = sha;
  const res = UrlFetchApp.fetch(url, { method: 'put', headers: headers, contentType: 'application/json',
                                       payload: JSON.stringify(body), muteHttpExceptions: true });
  if (res.getResponseCode() >= 300) throw new Error('GitHub ' + res.getResponseCode() + ': ' + res.getContentText());
  Logger.log('Pushed: ' + JSON.stringify(data.months.map(function (m) { return m.key; })));
}

/** Run once: schedules syncToGitHub daily at each hour in SYNC_HOURS (Apps Script runs it within that hour). */
function setupSchedule() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'syncToGitHub') ScriptApp.deleteTrigger(t);
  });
  SYNC_HOURS.forEach(function (h) {
    ScriptApp.newTrigger('syncToGitHub').timeBased().everyDays(1).atHour(h).nearMinute(0)
      .inTimezone('Asia/Kolkata').create();
  });
  Logger.log('Scheduled daily at ' + SYNC_HOURS.join(':00 and ') + ':00 IST');
}

function buildData_() {
  const sheet = findTab_(SpreadsheetApp.openById(SHEET_ID));
  const lastRow = sheet.getLastRow();
  const lastCol = sheet.getLastColumn();

  // Find columns by their header (row 2), so inserted columns don't break the sync
  const header = sheet.getRange(2, 1, 1, lastCol).getDisplayValues()[0].map(norm_);
  const find = function (label) {
    const i = header.indexOf(norm_(label));
    if (i < 0) throw new Error('Column not found: ' + label);
    return i;
  };
  COL.owner = find('Owner');
  COL.type  = find('Type of Creative');
  COL.name  = find('Name of Actor');
  COL.face  = find('Face Type');
  COL.month = find('Month');

  const rows = lastRow >= FIRST_DATA_ROW
    ? sheet.getRange(FIRST_DATA_ROW, 1, lastRow - FIRST_DATA_ROW + 1, lastCol).getDisplayValues()
    : [];
  const result = aggregate_(rows);
  result.generatedAt = new Date().toISOString();
  return result;
}

/** Optional: same counts as JSON if the script is ever published as a web app. */
function doGet() {
  return ContentService.createTextOutput(JSON.stringify(buildData_()))
    .setMimeType(ContentService.MimeType.JSON);
}

function aggregate_(rows) {
  const months = {};
  rows.forEach(function (r) {
    const m = monthKey_(r[COL.month]);
    if (!m) return;
    const cls = classify_(r);
    if (!cls) return;
    if (!months[m.key]) months[m.key] = { key: m.key, label: m.label, year: m.year, month: m.month, counts: emptyCounts_() };
    months[m.key].counts[cls]++;
  });
  const list = Object.keys(months).map(function (k) { return months[k]; })
    .sort(function (a, b) { return (a.year - b.year) || (a.month - b.month); });
  return { months: list };
}

function emptyCounts_() {
  return { staticBranded: 0, staticNonBranded: 0,
           videoAnnual: 0, videoNonAnnual: 0, videoNano: 0, videoBranded: 0 };
}

function classify_(r) {
  const type = norm_(r[COL.type]);
  const face = norm_(r[COL.face]);
  const name = norm_(r[COL.name]);
  if (type === 'video') {
    if (NANO_FACE_TYPES.indexOf(face) > -1) return 'videoNano';
    if (face === 'influenceraffiliate') {
      const annual = ANNUAL_DEAL.some(function (a) { return name.indexOf(a) === 0; });
      return annual ? 'videoAnnual' : 'videoNonAnnual';
    }
    return 'videoBranded';
  }
  if (type === 'static' || type === 'gif') {
    return NON_BRANDED_STATIC_FACE_TYPES.indexOf(face) > -1 ? 'staticNonBranded' : 'staticBranded';
  }
  return null;  // blank / other types are ignored
}

// "November'26", "Oct'26", "Sept'26" -> { key: '2026-11', ... }
function monthKey_(raw) {
  const s = String(raw || '').trim().toLowerCase();
  const m = s.match(/^([a-z]+)\W*(\d{2,4})$/);
  if (!m) return null;
  const idx = MONTHS.indexOf(m[1].slice(0, 3));
  if (idx < 0) return null;
  const year = m[2].length === 2 ? 2000 + Number(m[2]) : Number(m[2]);
  const mm = String(idx + 1).padStart(2, '0');
  return { key: year + '-' + mm, label: MONTH_NAMES[idx] + ' ' + year, year: year, month: idx + 1 };
}

function norm_(v) { return String(v || '').toLowerCase().replace(/[^a-z0-9]/g, ''); }

function findTab_(ss) {
  const target = norm_(TAB_NAME);
  const match = ss.getSheets().filter(function (s) { return norm_(s.getName()) === target; })[0];
  if (!match) throw new Error('Tab not found: ' + TAB_NAME);
  return match;
}


// =====================================================================================
// Reels / Statics: add new "Term - Brand" rows to public/creatives-weekly.json
// =====================================================================================
const BRAND_TAB = 'Term - Brand';
const WEEKLY_PATH = 'public/creatives-weekly.json';
const BCOL = { owner: 0, type: 2, name: 3, arn: 5, lang: 7, link: 20 };   // defaults; re-found by header each run

/** Columns by row-2 header; the Drive link column has no header, so it's the column holding Drive links. */
function findBrandCols_(headerRow, rows) {
  const h = headerRow.map(norm_);
  const at = function (label, def) { const i = h.indexOf(norm_(label)); return i < 0 ? def : i; };
  BCOL.owner = at('Owner', BCOL.owner); BCOL.type = at('Type of Creative', BCOL.type);
  BCOL.name = at('Name of Actor', BCOL.name); BCOL.arn = at('ARN', BCOL.arn); BCOL.lang = at('Language', BCOL.lang);
  const hits = {};
  rows.forEach(function (r) { r.forEach(function (v, i) { if (/\/(folders|file\/d)\//.test(v)) hits[i] = (hits[i] || 0) + 1; }); });
  const best = Object.keys(hits).sort(function (a, b) { return hits[b] - hits[a]; })[0];
  if (best !== undefined) BCOL.link = Number(best);
}

function syncWeekly() {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('Add GITHUB_TOKEN under Project Settings > Script properties');
  const gh = ghGet_(WEEKLY_PATH, token);
  const d = gh.json;
  const sheet = findTabNamed_(SpreadsheetApp.openById(SHEET_ID), BRAND_TAB);
  const last = sheet.getLastRow(), lastCol = sheet.getLastColumn();
  const rows = last >= FIRST_DATA_ROW ? sheet.getRange(FIRST_DATA_ROW, 1, last - FIRST_DATA_ROW + 1, lastCol).getDisplayValues() : [];
  findBrandCols_(sheet.getRange(2, 1, 1, lastCol).getDisplayValues()[0], rows);

  // First run: everything up to syncedThroughRow is already on the dashboard
  let synced = d.synced;
  if (!synced) {
    synced = [];
    rows.forEach(function (r, i) {
      if (FIRST_DATA_ROW + i <= (d.syncedThroughRow || 0) && isRow_(r)) synced.push(rowKey_(r));
    });
  }
  const seen = {}; synced.forEach(function (k) { seen[k] = 1; });

  const now = new Date();
  const today = Utilities.formatDate(now, 'Asia/Kolkata', 'yyyy-MM-dd');
  const wk = weekOf_(today);
  let week = d.weeks.filter(function (w) { return w.id === wk.id; })[0];
  let changed = false;

  rows.forEach(function (r, i) {
    if (!isRow_(r)) return;
    const key = rowKey_(r);
    if (seen[key]) return;
    if (!week) {
      week = { id: wk.id, title: wk.title, from: today, range: '', videos: [], statics: [] };
      d.weeks.unshift(week);
    }
    const isVideo = norm_(r[BCOL.type]) === 'video';
    const item = buildItem_(r, FIRST_DATA_ROW + i, isVideo);
    (isVideo ? week.videos : week.statics).unshift(item);
    seen[key] = 1; synced.push(key); changed = true;
  });

  // Retry rows that had no file in Drive yet
  d.weeks.forEach(function (w) {
    (w.videos || []).concat(w.statics || []).forEach(function (it) {
      const empty = it.files ? !it.files.length : !it.id;
      if (it.src && empty) {
        const f = driveFiles_(it.src);
        if (it.files) { it.files = images_(f).map(function (x) { return x.getId(); }); if (it.files.length) changed = true; }
        else { const v = pickVertical_(f); if (v) { it.id = v.getId(); it.file = v.getName(); it.at = v.getDateCreated().toISOString(); changed = true; } }
      }
    });
  });

  if (week && changed) {
    if (!week.from) week.from = today;
    week.range = 'Tracker rows added ' + dayRange_(week.from, today);
  }
  if (!changed && d.synced) { Logger.log('Reels / Statics: nothing new'); return; }
  d.synced = synced;
  delete d.syncedThroughRow;
  d.updatedAt = now.toISOString();
  ghPut_(WEEKLY_PATH, d, gh.sha, 'Reels / Statics: add new tracker rows', token);
  Logger.log('Reels / Statics updated');
}

function isRow_(r) { return String(r[BCOL.type]).trim() !== '' || String(r[BCOL.name]).trim() !== ''; }

function linkId_(s) { const m = String(s || '').match(/[-\w]{25,}/); return m ? m[0] : ''; }

function rowKey_(r) {
  return (linkId_(r[BCOL.link]) || 'nolink') + '|' + norm_(r[BCOL.type]) + '|' + norm_(r[BCOL.name]) + '|' + norm_(r[BCOL.lang]);
}

function buildItem_(r, rowNum, isVideo) {
  const name = String(r[BCOL.name]).trim() || ((String(r[BCOL.lang]).trim() || 'Untitled') + ' ' + (isVideo ? 'video' : 'static') + ' (no name, row ' + rowNum + ')');
  const src = linkId_(r[BCOL.link]);
  const files = src ? driveFiles_(src) : [];
  const base = { name: name, lang: String(r[BCOL.lang]).trim() || 'Unknown', owner: String(r[BCOL.owner]).trim(),
                 arn: String(r[BCOL.arn]).trim(), src: src };
  if (isVideo) {
    const v = pickVertical_(files);
    base.id = v ? v.getId() : '';
    base.file = v ? v.getName() : '';
    base.at = (v ? v.getDateCreated() : new Date()).toISOString();
  } else {
    const imgs = images_(files);
    base.at = (imgs[0] ? imgs[0].getDateCreated() : new Date()).toISOString();
    base.files = imgs.map(function (x) { return x.getId(); });
  }
  return base;
}

/** Files in a Drive folder (and its subfolders), or the file itself if the link is a file. */
function driveFiles_(id) {
  let err1 = '', err2 = '';
  try { return collect_(DriveApp.getFolderById(id), ''); } catch (e) { err1 = e.message; }
  try { const f = DriveApp.getFileById(id); f.getName(); f.path_ = ''; return [f]; } catch (e) { err2 = e.message; }
  Logger.log('Drive link not readable: ' + id + ' | folder: ' + err1 + ' | file: ' + err2);
  return [];
}

/** Manual check: lists what the script can see in one row's Drive folder. */
function testDrive() {
  ScriptApp.requireAllScopes(ScriptApp.AuthMode.FULL);
  const files = driveFiles_('1fwcWRfq_Ca9ZKQ1mp1snIdhCmPLi1ngq');
  Logger.log(files.length + ' files: ' + files.map(function (f) { return f.getName(); }).join(', '));
}

function collect_(folder, path) {
  const out = [];
  const fs = folder.getFiles();
  while (fs.hasNext()) { const f = fs.next(); f.path_ = path; out.push(f); }
  const sub = folder.getFolders();
  while (sub.hasNext()) { const s = sub.next(); collect_(s, path + '/' + s.getName()).forEach(function (f) { out.push(f); }); }
  return out;
}

const VERTICAL = /(^|[^0-9])0?9\s*[x\-*×_ ]\s*16([^0-9]|$)/i;

function pickVertical_(files) {
  const media = files.filter(function (f) { const m = f.getMimeType(); return m.indexOf('video/') === 0 || m === 'image/gif'; });
  const pool = media.length ? media : files;
  return pool.filter(function (f) { return VERTICAL.test(f.getName()) || VERTICAL.test(f.path_ || ''); })[0] || pool[0] || null;
}

function images_(files) {
  return files.filter(function (f) { return f.getMimeType().indexOf('image/') === 0; })
    .sort(function (a, b) { return a.getName() < b.getName() ? -1 : 1; });
}

// Week N of the month, weeks starting Monday (week 1 = the week holding the 1st)
function weekOf_(iso) {
  const p = iso.split('-').map(Number);
  const first = new Date(Date.UTC(p[0], p[1] - 1, 1));
  const offset = (first.getUTCDay() + 6) % 7;
  const n = Math.ceil((p[2] + offset) / 7);
  return { id: p[0] + '-' + String(p[1]).padStart(2, '0') + '-w' + n, title: 'Week ' + n + ' · ' + MONTH_NAMES[p[1] - 1] };
}

function dayRange_(a, b) {
  const short = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const A = a.split('-').map(Number), B = b.split('-').map(Number);
  if (a === b) return B[2] + ' ' + short[B[1] - 1];
  if (A[1] === B[1]) return A[2] + '–' + B[2] + ' ' + short[B[1] - 1];
  return A[2] + ' ' + short[A[1] - 1] + ' – ' + B[2] + ' ' + short[B[1] - 1];
}

function findTabNamed_(ss, name) {
  const target = norm_(name);
  const match = ss.getSheets().filter(function (s) { return norm_(s.getName()) === target; })[0];
  if (!match) throw new Error('Tab not found: ' + name);
  return match;
}

function ghGet_(path, token) {
  const url = 'https://api.github.com/repos/' + GH_REPO + '/contents/' + path + '?ref=' + GH_BRANCH;
  const res = UrlFetchApp.fetch(url, { headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' }, muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) throw new Error('GitHub ' + res.getResponseCode() + ': ' + res.getContentText());
  const j = JSON.parse(res.getContentText());
  let text;
  if (j.content) text = Utilities.newBlob(Utilities.base64Decode(j.content.replace(/\n/g, ''))).getDataAsString('UTF-8');
  else text = UrlFetchApp.fetch(j.download_url).getContentText('UTF-8');   // files over 1 MB
  return { sha: j.sha, json: JSON.parse(text) };
}

function ghPut_(path, obj, sha, message, token) {
  const url = 'https://api.github.com/repos/' + GH_REPO + '/contents/' + path;
  const body = { message: message, branch: GH_BRANCH, sha: sha,
                 content: Utilities.base64Encode(JSON.stringify(obj, null, 1), Utilities.Charset.UTF_8) };
  const res = UrlFetchApp.fetch(url, { method: 'put', contentType: 'application/json', payload: JSON.stringify(body),
                                       headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' }, muteHttpExceptions: true });
  if (res.getResponseCode() >= 300) throw new Error('GitHub ' + res.getResponseCode() + ': ' + res.getContentText());
}
