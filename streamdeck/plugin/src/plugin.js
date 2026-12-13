// Stream Deck Neo 用の自作プラグイン。
// - Infobar: Claude Code / Codex の 5 時間・7 日の使用率と時計。承認待ちの Space があればその表示に切り替える
// - Space キー: herdr の Space の状態と話題。エージェントが最近動いた順に並べる。押すとその Space に移ってターミナルを前に出す
// - Claude 5h / 7d キー、経過時間キー、PC⇄Mac キー
// - ページキー: 右下に今のページ番号を出し、押すと 1 ページ目に戻る。別のページに見るべきもの（承認待ち・Slack のメンション）があればそちらへ飛ぶ。
//   終わった Space や Slack の未読チャンネルは、飛ぶほどではないので上に小さく出すだけ
// - アプリキー（Mac は Dock のバッジで未読数を出す）、コマンド実行キー（Mac の「開く」は引数付きコマンドを走らせられないため）
// キーと Infobar の絵は render.js が SVG で組み立てる。
import streamDeck, { SingletonAction } from '@elgato/streamdeck';
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, realpathSync, statSync, openSync, readSync, closeSync } from 'node:fs';
import { homedir, cpus, freemem, totalmem } from 'node:os';
import { LaciaMotion, overlayLacia, PageLacia, overlayPageLacia, frameAt } from './lacia.js';
import { writeDeviceHealth } from './device-health.js';
import laciaFrames from './lacia-frames.json' with { type: 'json' };
import { delimiter, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { appKey, infobar, limitKey, pageKey, spaceKey, switchKey, timerKey } from './render.js';

const win = process.platform === 'win32';
const log = streamDeck.logger;
// プラグインのフォルダは dotfiles への junction / symlink。実体をたどって streamdeck/ の下のスクリプトを使う
const STREAMDECK_DIR = join(dirname(realpathSync(fileURLToPath(import.meta.url))), '..', '..', '..');
const ID = 'io.github.parin1213.desk';
// プラグインのフォルダ（bin/plugin.js の 1 つ上）
const PLUGIN_DIR = join(dirname(fileURLToPath(import.meta.url)), '..');

// ---- データ ----------------------------------------------------------------

// Stream Deck から起動されたプロセスは PATH が素の状態なので、Mac では mise と Homebrew の置き場所を足す
const env = win ? process.env : { ...process.env, PATH: [join(homedir(), '.local', 'share', 'mise', 'shims'), '/opt/homebrew/bin', process.env.PATH].join(delimiter) };
// Mac の Node はコマンド名を渡すと PATH の先頭から 1 つずつ起動を試し、外れるたびにプロセスが生まれる。
// /usr/bin は PATH の 50 番目前後にあり、lsappinfo を 3 秒ごとに呼ぶだけで毎秒 30 個ほど作って
// syspolicyd の CPU を張り付かせるので、初回に絶対パスを引いて使い回す
const resolved = new Map();
function resolveCmd(cmd) {
  if (win || cmd.includes('/')) return cmd;
  if (!resolved.has(cmd)) {
    const dir = env.PATH.split(delimiter).find((d) => d && existsSync(join(d, cmd)));
    resolved.set(cmd, dir ? join(dir, cmd) : cmd);
  }
  return resolved.get(cmd);
}
const run = (cmd, args, timeout = 10_000) => new Promise((resolve) => {
  execFile(resolveCmd(cmd), args, { windowsHide: true, timeout, encoding: 'utf8', env }, (err, stdout, stderr) => resolve({ ok: !err, stdout, stderr, error: err?.message }));
});

// Stream Deck から起動されたプロセスは PATH が素の状態のことがあるので、mise の置き場所も探す
function findHerdr() {
  const exe = win ? 'herdr.exe' : 'herdr';
  for (const dir of (process.env.PATH || '').split(delimiter)) {
    if (dir && existsSync(join(dir, exe))) return join(dir, exe);
  }
  const installs = win ? join(process.env.LOCALAPPDATA || '', 'mise', 'installs') : join(homedir(), '.local', 'share', 'mise', 'installs');
  try {
    for (const tool of readdirSync(installs).filter((d) => /herdr/.test(d))) {
      const versions = readdirSync(join(installs, tool)).filter((v) => /^\d/.test(v))
        .sort((a, b) => b.localeCompare(a, undefined, { numeric: true }));
      for (const v of versions) {
        for (const p of [join(installs, tool, v, exe), join(installs, tool, v, 'bin', exe)]) if (existsSync(p)) return p;
      }
    }
  } catch {}
  return null;
}
let herdrBin = findHerdr();
let spacesObservedAt = 0;

// herdr の Space 一覧。サーバーが動いていなければ空（herdr はここから起動されない）
async function readSpaces() {
  herdrBin ??= findHerdr();
  if (!herdrBin) return [];
  const r = await run(herdrBin, ['api', 'snapshot'], 5000);
  if (!r.ok) return [];
  try {
    const s = JSON.parse(r.stdout).result.snapshot;
    if (!Array.isArray(s.workspaces)) return [];
    spacesObservedAt = Date.now();
    return s.workspaces.map((w) => ({
      id: w.workspace_id, number: w.number, status: w.agent_status || 'idle', focused: w.focused,
      topic: w.tokens?.topic || '', label: w.label || '',
    })).sort((a, b) => a.number - b.number);
  } catch { return []; }
}

const readJson = (p) => { try { return JSON.parse(readFileSync(p, 'utf8')); } catch { return null; } };

// リセット時刻を過ぎた枠は 0% とみなす（ステータスラインは Claude の画面が更新されたときにしか書かないため）
const windowOf = (pct, resetsAt, updatedAt) => {
  if (pct == null) return null;
  const now = Date.now() / 1000;
  const reset = resetsAt != null && resetsAt < now;
  return { pct: reset ? 0 : Math.round(pct), resetsAt: reset ? null : resetsAt, updatedAt };
};

function readClaude() {
  const j = readJson(join(homedir(), '.claude', 'cache', 'rate-limit.json'));
  if (!j) return null;
  const updatedAt = Date.parse(j.updated_at) / 1000;
  return { h5: windowOf(j.five_hour_pct, j.five_hour_resets_at, updatedAt), d7: windowOf(j.seven_day_pct, j.seven_day_resets_at, updatedAt) };
}

// Codex は rate_limits を各セッションのログ（rollout-*.jsonl）に書く。新しいファイルから順に見て、最初に見つかった値を使う。
// 起動直後のセッションはまだ rate_limits を書いていないことがあるので、1 ファイルで諦めない。
// 上限に達すると primary / secondary が null になり rate_limit_reached_type だけが入る。そのときは reached を返す
function readCodex() {
  const root = join(process.env.CODEX_HOME || join(homedir(), '.codex'), 'sessions');
  const files = [];
  const collect = (dir, depth) => {
    let names;
    try { names = readdirSync(dir).sort().reverse(); } catch { return; }
    for (const n of names) {
      if (files.length >= 20) return;
      if (depth > 0) collect(join(dir, n), depth - 1);
      else if (n.startsWith('rollout-') && n.endsWith('.jsonl')) files.push(join(dir, n));
    }
  };
  collect(root, 3);
  files.sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
  for (const file of files) {
    const fd = openSync(file, 'r');
    const size = statSync(file).size, len = Math.min(size, 512 * 1024);
    const buf = Buffer.alloc(len);
    readSync(fd, buf, 0, len, size - len);
    closeSync(fd);
    const lines = buf.toString('utf8').split('\n');
    for (let i = lines.length - 1; i >= 0; i--) {
      if (!lines[i].includes('"rate_limits"')) continue;
      let e;
      try { e = JSON.parse(lines[i]); } catch { continue; }
      const rl = findKey(e, 'rate_limits');
      if (!rl) continue;
      const updatedAt = Date.parse(e.timestamp) / 1000 || statSync(file).mtimeMs / 1000;
      if (!rl.primary) {
        if (rl.rate_limit_reached_type) return { reached: rl.rate_limit_reached_type, updatedAt };
        continue;
      }
      return { h5: windowOf(rl.primary.used_percent, rl.primary.resets_at, updatedAt), d7: windowOf(rl.secondary?.used_percent, rl.secondary?.resets_at, updatedAt), updatedAt };
    }
  }
  return null;
}
const findKey = (o, k) => {
  if (!o || typeof o !== 'object') return null;
  if (k in o) return o[k];
  for (const v of Object.values(o)) { const f = findKey(v, k); if (f) return f; }
  return null;
};

// 同じ絵を送り直さない（Stream Deck への送信を減らす）
const lastImage = new Map();
const setImage = (a, url) => { if (lastImage.get(a.id) !== url) { lastImage.set(a.id, url); a.setImage(url); } };

// ---- アクション -------------------------------------------------------------

let spaces = [];
let claude = null, codex = null;

// Space ごとの「エージェントが最後に動いた時刻」。作業中・承認待ちの間と、状態が変わった瞬間を動いたとみなす。
// herdr で Space を開いただけでは数えない（キーを押すたびに並びが入れ替わると、押したいキーの位置が動くため）。
// herdr の snapshot には時刻が無いので、プラグインが観測して global settings に残す（Stream Deck を再起動しても並びを保つ）
let lastActive = {};
// global settings は丸ごと置き換わるので、読んだものに足して書く
let globals = {};
// ページキーが出た（= 入っている）同梱のプロファイル。接続中にも届くので、ここで用意しておく
const shown = new Set(), shownWaiters = new Map();
function profileShown(name) { if (!name) return; shown.add(name); shownWaiters.get(name)?.(); }
function saveGlobals(patch) { globals = { ...globals, ...patch }; streamDeck.settings.setGlobalSettings(globals).catch(() => {}); }
const lastStatus = new Map();
let activeDirty = false, activeSavedAt = 0;
function trackActivity() {
  const now = Date.now();
  const ids = new Set(spaces.map((s) => s.id));
  for (const s of spaces) {
    const changed = lastStatus.has(s.id) && lastStatus.get(s.id) !== s.status;
    if (!(s.id in lastActive) || changed || s.status === 'working' || s.status === 'blocked') { lastActive[s.id] = now; activeDirty = true; }
    lastStatus.set(s.id, s.status);
  }
  for (const id of Object.keys(lastActive)) if (!ids.has(id)) { delete lastActive[id]; activeDirty = true; }
  if (activeDirty && now - activeSavedAt > 30_000) {
    activeDirty = false; activeSavedAt = now;
    saveGlobals({ lastActive });
  }
}
// 最近動いた順。同じ時刻なら Space の番号順
const recentSpaces = () => [...spaces].sort((a, b) => (lastActive[b.id] || 0) - (lastActive[a.id] || 0) || a.number - b.number);

class Space extends SingletonAction {
  manifestId = `${ID}.space`;
  // 最近動いた順の何番目を出すかは設定の slot、無ければ置いた列（左から 1, 2, …）
  slot(a, settings) { return Number(settings?.slot) || (a.coordinates?.column ?? 0) + 1; }
  spaceAt(a) { return recentSpaces()[this.slot(a, this.settings.get(a.id)) - 1]; }
  settings = new Map();
  motions = new Map();
  poses = new Map();
  render(a) {
    const base = spaceKey(this.slot(a, this.settings.get(a.id)), this.spaceAt(a));
    const top = a.coordinates?.row === 0 && a.coordinates.column >= 0 && a.coordinates.column < 4;
    const pose = top && this.poses.get(a.device.id);
    setImage(a, pose ? overlayLacia(base, a.coordinates.column, pose, laciaFrames) : base);
  }
  animate(dt, load) {
    const actions = [...this.actions];
    const devices = new Set(actions.map((a) => a.device.id));
    for (const id of this.motions.keys()) if (!devices.has(id)) { this.motions.delete(id); this.poses.delete(id); }
    for (const id of devices) {
      if (!this.motions.has(id)) this.motions.set(id, new LaciaMotion());
      const completeRow = new Set(actions.filter((a) => a.device.id === id && a.coordinates?.row === 0).map((a) => a.coordinates.column)).size === 4;
      this.poses.set(id, this.motions.get(id).advance(dt, {
        enabled: globals.laciaEnabled !== false && completeRow,
        fresh: spaces.length > 0 && Date.now() - spacesObservedAt < 5000,
        working: spaces.some((s) => s.status === 'working'),
        blocked: spaces.some((s) => s.status === 'blocked'), ...load,
      }));
    }
    this.refresh();
  }
  async onWillAppear(ev) { this.settings.set(ev.action.id, ev.payload.settings); lastImage.delete(ev.action.id); this.render(ev.action); }
  async onDidReceiveSettings(ev) { this.settings.set(ev.action.id, ev.payload.settings); this.render(ev.action); }
  async onKeyDown(ev) {
    const sp = this.spaceAt(ev.action);
    if (!sp || !herdrBin) return ev.action.showAlert();
    await run(herdrBin, ['workspace', 'focus', sp.id]);
    await focusTerminal();
    refreshSpaces();
  }
  refresh() { for (const a of this.actions) this.render(a); }
}

// streamdeck/ の下の PowerShell スクリプトを窓を出さずに走らせる。pwsh が無ければ Windows PowerShell で
let pwsh;
async function ps(file, args, timeout) {
  pwsh ??= (await run('pwsh', ['-NoProfile', '-Command', '1'])).ok ? 'pwsh' : 'powershell.exe';
  return run(pwsh, ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', join(STREAMDECK_DIR, file), ...args], timeout);
}

async function focusTerminal() {
  if (win) {
    await ps('focus-app.ps1', ['-Process', 'WindowsTerminal', '-Launch', 'wt.exe', '-Arguments', 'herdr']);
  } else {
    await run('open', ['-a', process.env.DESK_TERMINAL || 'Ghostty']);
  }
}

class Limit extends SingletonAction {
  constructor(kind) { super(); this.kind = kind; this.manifestId = `${ID}.claude-${kind}`; }
  render(a) { setImage(a, limitKey(`Claude ${this.kind}`, claude?.[this.kind === '5h' ? 'h5' : 'd7'], this.kind === '7d')); }
  async onWillAppear(ev) { lastImage.delete(ev.action.id); this.render(ev.action); }
  refresh() { for (const a of this.actions) this.render(a); }
}

class Infobar extends SingletonAction {
  manifestId = `${ID}.infobar`;
  async onWillAppear(ev) {
    if (!ev.action.isNeoInfobar()) return;
    await ev.action.setFeedbackLayout('layouts/infobar.json');
    lastImage.delete(ev.action.id);
    this.render(ev.action);
  }
  render(a) {
    const url = infobar(claude, codex, spaces);
    if (lastImage.get(a.id) !== url) { lastImage.set(a.id, url); a.setFeedback({ canvas: url }); }
  }
  refresh() { for (const a of this.actions) if (a.isNeoInfobar()) this.render(a); }
}

// 押すと 0 から数え直す。1 秒以上の長押しで止める。状態はキーごと
class Timer extends SingletonAction {
  manifestId = `${ID}.timer`;
  timers = new Map();
  async onWillAppear(ev) { lastImage.delete(ev.action.id); setImage(ev.action, timerKey(this.timers.get(ev.action.id))); }
  async onKeyDown(ev) { this.timers.set(ev.action.id, { ...this.timers.get(ev.action.id), down: Date.now() }); }
  async onKeyUp(ev) {
    const t = this.timers.get(ev.action.id) || {};
    const long = t.down && Date.now() - t.down >= 1000;
    this.timers.set(ev.action.id, long ? {} : { start: Date.now() });
    setImage(ev.action, timerKey(this.timers.get(ev.action.id)));
  }
  tick() { for (const a of this.actions) if (this.timers.get(a.id)?.start) setImage(a, timerKey(this.timers.get(a.id))); }
}

// Dell を相手のマシンに切り替える。PC からは Mac（TB4 = 0x19）に、Mac からは PC（DP = 0x0F = 15）に。
// 切り替えたらこちらの画面もロックする（相手のマシンを使っている間、こちらを開けたままにしないため）
const SWITCH_TO = win ? 'Mac' : 'PC';
// Mac は「画面をロック」（⌃⌘Q、key code 12 = Q）を System Events で押す。ホットキーのキーと同じく Stream Deck のアクセシビリティの許可で動く
const lock = () => win
  ? run('rundll32.exe', ['user32.dll,LockWorkStation'])
  : run('osascript', ['-e', 'tell application "System Events" to key code 12 using {control down, command down}']);
class SwitchInput extends SingletonAction {
  manifestId = `${ID}.switch-input`;
  async onWillAppear(ev) { lastImage.delete(ev.action.id); setImage(ev.action, switchKey(false, SWITCH_TO)); }
  async onKeyDown(ev) {
    setImage(ev.action, switchKey(true, SWITCH_TO));
    const r = win
      ? await ps('switch-input.ps1', ['-Model', 'U2725QE', '-Source', '0x19'], 30_000)
      : await run(join(STREAMDECK_DIR, 'switch-input.sh'), ['U2725QE', '15'], 30_000);
    setImage(ev.action, switchKey(false, SWITCH_TO));
    // 切り替えに失敗したらロックしない（この画面を見たまま原因を確かめられるように）
    if (!r.ok) { log.error(`switch-input 失敗: ${r.stderr}`); return ev.action.showAlert(); }
    const l = await lock();
    if (!l.ok) { log.error(`lock 失敗: ${l.error || ''} ${l.stderr}`); ev.action.showAlert(); }
  }
}

// アプリを開くキー。設定: path（開くアプリ）、icon（icons/ の PNG の名前）、badge（Dock のバッジを読むアプリ名。Mac だけ）。
// Stream Deck は SVG に埋め込んだ PNG を描けないので、バッジを重ねた絵は make-icons-mac.sh が
// icons/badges/<icon>-<1〜9 | 9+ | dot>.png に作っておき、件数に合うものをそのまま送る
const pngs = new Map();
const pngOf = (file) => {
  if (!pngs.has(file)) {
    try { pngs.set(file, 'data:image/png;base64,' + readFileSync(join(STREAMDECK_DIR, 'icons', file)).toString('base64')); } catch { pngs.set(file, null); }
  }
  return pngs.get(file);
};
// 件数が 10 以上なら 9+、数字でない（•）なら dot
const badgeFile = (icon, badge) => `badges/${icon}-${/^\d+$/.test(badge) ? (Number(badge) > 9 ? '9+' : badge) : 'dot'}.png`;
const appImage = (icon, badge) => (icon && badge && pngOf(badgeFile(icon, badge))) || (icon && pngOf(`${icon}.png`)) || appKey(badge);
// lsappinfo の StatusLabel が Dock のバッジ。権限なしで読める。アプリが動いていなければ空
async function readBadge(app) {
  const r = await run('lsappinfo', ['info', '-only', 'StatusLabel', app], 3000);
  return r.stdout.match(/"label"="([^"]*)"/)?.[1] || '';
}
class App extends SingletonAction {
  manifestId = `${ID}.app`;
  settings = new Map();
  badges = new Map();
  render(a) {
    const st = this.settings.get(a.id) || {};
    setImage(a, appImage(st.icon, this.badges.get(a.id)));
  }
  async onWillAppear(ev) { this.settings.set(ev.action.id, ev.payload.settings); lastImage.delete(ev.action.id); this.render(ev.action); }
  async onDidReceiveSettings(ev) { this.settings.set(ev.action.id, ev.payload.settings); this.render(ev.action); }
  async onKeyDown(ev) {
    const { path } = this.settings.get(ev.action.id) || {};
    if (!path) return ev.action.showAlert();
    const r = win ? await run(path, []) : await run('open', ['-a', path]);
    if (!r.ok) { log.error(`app 失敗: ${path} ${r.stderr}`); ev.action.showAlert(); }
  }
  async refresh() {
    if (win) return;
    for (const a of this.actions) {
      const app = this.settings.get(a.id)?.badge;
      if (!app) continue;
      const badge = await readBadge(app);
      if (badge !== this.badges.get(a.id)) log.info(`badge ${app}: "${this.badges.get(a.id) ?? ''}" -> "${badge}"`);
      this.badges.set(a.id, badge);
      this.render(a);
    }
  }
}

// 右下のページキー。設定: profile（manifest の Profiles の Name）、page（1 始まり）、pages（ページ数）。
// ページを移れるのはプラグインに同梱したプロファイルだけなので、3 つのプロファイルは gen-profiles.mjs が plugin の profiles/ に書く
const AI_PAGE = 2, MAIN_PAGE = 1;
// プロファイルに切り替わったときに開くページ（ターミナルが前に来たら AI ページ）。
// Stream Deck はアプリで切り替えたときに前に開いていたページを覚えていないので、プラグインが開き直す
const OPEN_PAGE = { 'profiles/terminal': AI_PAGE };
// Slack の Dock バッジ。数字はメンション / DM の件数、「•」は未読のチャンネルがあるだけ。飛ぶのは数字のときだけ
let slackBadge = '';
const slackMentions = () => (/^\d+$/.test(slackBadge) ? slackBadge : '');
// 見るべきものがあるページ。上にあるものほど先に出す
function alerts() {
  const list = [];
  const blocked = spaces.filter((s) => s.status === 'blocked').length;
  if (blocked) list.push({ page: AI_PAGE, kind: 'ai', title: 'AI', count: String(blocked) });
  if (slackMentions()) list.push({ page: MAIN_PAGE, kind: 'slack', title: 'Slack', count: slackMentions() });
  return list;
}
class Page extends SingletonAction {
  manifestId = `${ID}.page`;
  settings = new Map();
  target(a) { const { page } = this.settings.get(a.id) || {}; return alerts().find((x) => x.page !== page); }
  // 終わったがまだ見ていない Space の数。AI ページでは Space のキーで見えるので出さない
  done(a) { const { page } = this.settings.get(a.id) || {}; return page === AI_PAGE ? 0 : spaces.filter((s) => s.status === 'done').length; }
  // 上の小さな帯。Slack の未読チャンネルは、Slack のキーが見えている 1 ページ目では出さない
  notes(a) {
    const { page } = this.settings.get(a.id) || {};
    const list = [];
    const done = this.done(a);
    if (done) list.push({ kind: 'done', label: `AI 完了 ${done}`, to: 'AI' });
    if (slackBadge && !slackMentions() && page !== MAIN_PAGE) list.push({ kind: 'slack', label: 'Slack 未読' });
    return list;
  }
  pets = new Map();
  render(a) {
    const { page = 1, pages = 4 } = this.settings.get(a.id) || {};
    const target = this.target(a), notes = this.notes(a);
    let image = pageKey(page, pages, target, notes);
    if (page !== AI_PAGE && !target && !notes.length && globals.laciaEnabled !== false) {
      if (!this.pets.has(a.id)) this.pets.set(a.id, new PageLacia(Date.now()));
      const pose = this.pets.get(a.id).frame(Date.now());
      const frames = (laciaFrames[pose.name] || laciaFrames.idle).frames;
      image = overlayPageLacia(image, frameAt(frames, pose.elapsed).png, pose.x);
    }
    setImage(a, image);
  }
  onWillDisappear(ev) { this.pets.delete(ev.action.id); this.settings.delete(ev.action.id); lastImage.delete(ev.action.id); }
  tick() { for (const a of this.actions) this.render(a); }
  // デバイスごとに今出ているプロファイル。別のプロファイルからページキーが出たら「切り替わった」とみなす
  current = new Map();
  async onWillAppear(ev) {
    const st = ev.payload.settings || {};
    this.settings.set(ev.action.id, st); lastImage.delete(ev.action.id); this.render(ev.action);
    profileShown(st.profile);
    const dev = ev.action.device.id;
    if (!st.profile || this.current.get(dev) === st.profile) return;
    this.current.set(dev, st.profile);
    // 切り替わった瞬間だけ開くページへ移す。同じプロファイルの中で 1 ページ目に戻ったときは動かさない
    const open = OPEN_PAGE[st.profile];
    if (open && st.page !== open) await streamDeck.profiles.switchToProfile(dev, st.profile, open - 1);
  }
  async onDidReceiveSettings(ev) { this.settings.set(ev.action.id, ev.payload.settings); this.render(ev.action); }
  async onKeyDown(ev) {
    const { profile, page = 1 } = this.settings.get(ev.action.id) || {};
    // 終わった Space があれば、どのページからでも AI ページへ（done は AI ページでは 0）
    const dest = this.target(ev.action)?.page ?? (this.done(ev.action) ? AI_PAGE : MAIN_PAGE);
    if (dest === page) return;
    if (!profile) return ev.action.showAlert();
    // switchToProfile のページは 0 始まり
    await streamDeck.profiles.switchToProfile(ev.action.device.id, profile, dest - 1);
  }
  refresh() { for (const a of this.actions) this.render(a); }
  // Slack の未読は Dock のバッジ（Mac だけ）。Slack のキーが見えていないページでも読む
  async readSlack() { if (!win) { slackBadge = await readBadge('Slack'); this.refresh(); } }
}

// コマンドを実行するキー。設定: cmd（実行ファイル。streamdeck/ の下にあるスクリプトは名前だけでよい）、args（配列）。絵はプロファイルの画像を使う
class Run extends SingletonAction {
  manifestId = `${ID}.run`;
  async onKeyDown(ev) {
    const { cmd, args = [] } = ev.payload.settings || {};
    if (!cmd) return ev.action.showAlert();
    const local = join(STREAMDECK_DIR, cmd);
    const file = !cmd.startsWith('/') && existsSync(local) ? local : cmd;
    const r = await run(file, args, 60_000);
    if (!r.ok) { log.error(`run 失敗: ${file} ${r.error || ''} ${r.stderr}`); ev.action.showAlert(); }
  }
}

const space = new Space(), limit5 = new Limit('5h'), limit7 = new Limit('7d'), bar = new Infobar(), timer = new Timer(), app = new App(), page = new Page();
for (const a of [space, limit5, limit7, bar, timer, app, page, new SwitchInput(), new Run()]) streamDeck.actions.registerAction(a);

// ---- 更新 ------------------------------------------------------------------

let polling = false;
async function refreshSpaces() {
  if (polling) return;
  polling = true;
  try {
    // 表示しているキーが無ければ herdr を呼ばない
    if ([...space.actions].length || [...bar.actions].length) { spaces = await readSpaces(); trackActivity(); }
    space.refresh();
    bar.refresh();
    page.refresh();
  } finally { polling = false; }
}
function refreshLimits() {
  claude = readClaude();
  codex = readCodex();
  limit5.refresh(); limit7.refresh(); bar.refresh();
}

// 承認待ちに変わったのをすぐ出したいので herdr は 1.5 秒ごと。使用率のファイルは 10 秒ごと
// CPU の累積時間の差とメモリ使用率を毎秒読む。外部プロセスは起動しない。
let previousCpu;
let sampledAt = 0, load = { cpu: 0, memory: 0 };
let animatedAt = Date.now();
function sampleLoad() {
  const now = Date.now();
  if (now - sampledAt < 1000) return load;
  sampledAt = now;
  try {
    const current = cpus().reduce((sum, c) => {
      sum.idle += c.times.idle;
      sum.total += Object.values(c.times).reduce((a, b) => a + b, 0);
      return sum;
    }, { idle: 0, total: 0 });
    const delta = previousCpu && current.total - previousCpu.total;
    load = { cpu: delta > 0 ? Math.max(0, Math.min(1, 1 - (current.idle - previousCpu.idle) / delta)) : 0,
      memory: Math.max(0, Math.min(1, 1 - freemem() / totalmem())) };
    previousCpu = current;
  } catch { load = { cpu: 0, memory: 0 }; }
  return load;
}
setInterval(() => {
  const now = Date.now(), dt = (now - animatedAt) / 1000;
  animatedAt = now;
  if ([...space.actions].length) space.animate(dt, sampleLoad());
}, 40);
setInterval(() => page.tick(), 100);
setInterval(refreshSpaces, 1500);
setInterval(refreshLimits, 10_000);
// 未読数は 3 秒ごと
setInterval(() => { app.refresh(); page.readSlack(); }, 3000);
setInterval(() => { timer.tick(); bar.refresh(); }, 1000);
refreshLimits();

await streamDeck.connect();
if (win) {
  const publishHealth = () => {
    try { writeDeviceHealth(join(homedir(), '.local', 'state', 'streamdeck-device-health.json'), streamDeck.devices); }
    catch (error) { log.error(`接続状態の保存に失敗: ${error.message}`); }
  };
  publishHealth();
  setInterval(publishHealth, 10_000);
}
const stored = (await streamDeck.settings.getGlobalSettings()) || {};
// 接続前に観測した分（初回は全部「今」になる）より、前回保存した時刻を優先する
lastActive = { ...lastActive, ...(stored.lastActive || {}) };
globals = { ...globals, ...stored, lastActive };

// 同梱のプロファイルは、プラグインが切り替えようとしたときに Stream Deck が「インストールしますか」と聞いて入れる。
// 確認が出ている間に頼んだ切り替えは捨てられるので、1 つずつ頼み、そのプロファイルのページキーが出る（= 入った）のを待って次へ進む。
// gen-profiles.mjs が作り直したら（中身が前回と違えば）全部を頼み直し、全部入ったら中身の hash を覚える（入らなければ次の起動でまた頼む）。
// 入っているプロファイルは上書きされないので、作り直したときは先に Stream Deck で同名のプロファイルを消しておく（README）
const waitShown = (name, ms) => new Promise((resolve) => {
  const t = setTimeout(() => { shownWaiters.delete(name); resolve(false); }, ms);
  shownWaiters.set(name, () => { clearTimeout(t); shownWaiters.delete(name); resolve(true); });
});
async function installProfiles() {
  const names = (readJson(join(PLUGIN_DIR, 'manifest.json'))?.Profiles || []).map((p) => p.Name);
  const files = names.map((n) => join(PLUGIN_DIR, `${n}.streamDeckProfile`)).filter((f) => existsSync(f));
  if (files.length !== names.length) return log.warn('同梱のプロファイルが揃っていない。gen-profiles.mjs を実行する');
  const hash = createHash('sha256');
  for (const f of files) hash.update(readFileSync(f));
  const digest = hash.digest('hex');
  if (globals.profiles === digest) return;
  let all = true;
  for (const d of streamDeck.devices) {
    for (const n of names.filter((x) => !shown.has(x))) {
      const wait = waitShown(n, 120_000);
      await streamDeck.profiles.switchToProfile(d.id, n, 0);
      const ok = await wait;
      log.info(`同梱のプロファイル ${n}: ${ok ? '入った' : '入らなかった'}`);
      all &&= ok;
    }
    await streamDeck.profiles.switchToProfile(d.id, names[0], 0);
  }
  if (all) saveGlobals({ profiles: digest });
}
// 接続した直後はデバイスの一覧がまだ空のことがあるので、少し待つ
setTimeout(() => installProfiles().catch((e) => log.error(`プロファイルの切り替えに失敗: ${e}`)), 5000);
