import { execFile, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, rmdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import net from 'node:net';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as delay } from 'node:timers/promises';
import { promisify } from 'node:util';

const run = promisify(execFile);

// Windows 版 Herdr はソケットのフルパスをそのまま名前付きパイプ名に使う。
async function* replies(socketPath, method, params) {
  const socket = net.createConnection('\\\\.\\pipe\\' + socketPath);
  const lines = createInterface({ input: socket, crlfDelay: Infinity });
  try {
    socket.write(JSON.stringify({ id: 'mobile', method, params }) + '\n');
    for await (const line of lines) {
      const response = JSON.parse(line);
      if (response.error) {
        throw Object.assign(new Error(response.error.message), { code: response.error.code });
      }
      yield response;
    }
  } finally {
    lines.close();
    socket.destroy();
  }
}

async function request(socketPath, method, params) {
  for await (const response of replies(socketPath, method, params)) return response.result;
  throw new Error('Herdr から応答がありません。');
}

async function sync() {
  const { HERDR_ENV, HERDR_BIN_PATH: herdr, HERDR_SOCKET_PATH: socket, HERDR_SESSION: session = 'default' } = process.env;
  if (HERDR_ENV !== '1' || !herdr || !socket) throw new Error('Herdr プラグインとして実行してください。');
  const core = path.join(process.env.LOCALAPPDATA, 'Programs', 'herdr-core', 'hc.exe');
  if (!existsSync(core)) return;
  const { agents } = await request(socket, 'agent.list', {});
  const codex = agents.filter(a => a.agent?.toLowerCase() === 'codex' && a.pane_id && a.terminal_id);
  if (!codex.length) return;

  // Core の初回起動時に、元ペインの ID やプラグインのコンテキストを引き継がせない。
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !k.startsWith('HERDR_')));
  const hc = async args => JSON.parse((await run(core, args, { env, windowsHide: true, maxBuffer: 8 << 20 })).stdout);
  const live = async label => (await hc(['ls', '--json', '--label', label])).terminals;
  const existing = new Set((await live('herdr-mobile=codex')).map(t => t.name));
  for (const agent of codex) {
    const key = createHash('sha256').update(JSON.stringify([socket, agent.terminal_id])).digest('hex').slice(0, 20);
    const { name: base, display } = inboxName(agent, session);
    // 会話タイトルが後で変わっても同じペインを二重に登録しない。
    const label = 'herdr-mobile-id=' + key;
    if (existing.has('codex-' + key) || (await live(label)).length) continue;
    const name = existing.has(base) ? base.slice(0, 25) + '-' + key.slice(0, 6) : base;
    try {
      await withInboxFolder(display, cwd => hc(['run', '--json', '--bg', '--rm', '--no-parent', '--name', name,
        '--label', 'herdr-mobile=codex', '--label', label, '--cwd', cwd, '--', process.execPath, import.meta.filename,
        'view', herdr, session, socket, agent.pane_id, agent.terminal_id]));
      existing.add(name);
    } catch (error) {
      // 別の起動・状態変更フックが同時に同じペインを登録した場合。
      if (!(await live(label)).length) throw error;
    }
  }
}

// Android は起動フォルダの末尾を太字で表示し、区切りは / だけを認識する。
// Core に登録する間だけ空のフォルダを用意する。元のペインの作業場所は変えない。
export async function withInboxFolder(display, start) {
  const base = mkdtempSync(path.join(tmpdir(), 'herdr-inbox-'));
  const folder = path.join(base, display);
  if (path.dirname(folder) !== base || path.basename(folder) !== display) {
    rmdirSync(base);
    throw new Error('受信箱の表示名にパスを使えません。');
  }
  try {
    mkdirSync(folder);
    return await start(folder.replaceAll('\\', '/'));
  } finally {
    // Windows では表示プロセスが起動フォルダを離れるまで少し待つ。空の場合だけ片付ける。
    for (let i = 0; i < 20; i++) {
      try {
        if (existsSync(folder)) rmdirSync(folder);
        rmdirSync(base);
        break;
      } catch (err) {
        if (!['EBUSY', 'EPERM', 'EACCES'].includes(err.code)) break;
        await delay(60);
      }
    }
  }
}

// 端末名は Core の制約内に収め、日本語の会話名は画面と状態通知の両方に載せる。
function clean(value) {
  return (value ?? '').replace(/[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]/g, ' ')
    .replace(/\s+/g, ' ').trim();
}

function slug(value) {
  return value.normalize('NFKC').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
}

export function inboxName(agent, session = 'default') {
  const folder = clean(path.win32.basename(agent.cwd || ''));
  const location = clean(agent.pane_id);
  const scope = session === 'default' ? '' : clean(session);
  const raw = clean(agent.terminal_title_stripped || agent.terminal_title)
    .replace(/^[\u2800-\u28ff]+\s*/, '')
    .replace(/^(?:\[[ .!]*\]\s*)?Action Required\s*\|\s*/i, '');
  const suffix = ' | ' + folder;
  const chat = folder && raw.endsWith(suffix) ? raw.slice(0, -suffix.length) : raw;
  const topic = [agent.name, agent.title, chat].map(clean).find(s => s && !/^codex(?: cli)?$/i.test(s));
  const title = [[scope, location].filter(Boolean).join('/'), topic || folder || 'Codex',
    topic && folder && topic !== folder ? folder : ''].filter(Boolean).join(' · ');
  const id = slug(location.replaceAll(':', ''));
  const hint = slug(topic || '') || slug(folder) || 'codex';
  const name = [id, slug(scope), hint].filter(Boolean).join('-').slice(0, 32).replace(/-+$/, '');
  const number = location.replace(/^w([a-z0-9]+):p(\d+)$/i, (_, workspace, pane) =>
    pane === '1' ? workspace : workspace + '.' + pane);
  const caption = [number, scope, topic || folder || 'Codex'].filter(Boolean).join('・');
  const display = Array.from(caption.replace(/[<>:"/\\|?*]/g, ' ').replace(/\s+/g, ' '))
    .slice(0, 40).join('').replace(/[. ]+$/, '');
  return { name, display, title: Array.from(title).slice(0, 112).join('') };
}

export function report(agent, session) {
  if (!['working', 'blocked', 'idle', 'done'].includes(agent.agent_status)) return '\x1b]7501;state=clear\x07';
  const { title } = inboxName(agent, session);
  return `\x1b]2;${title}\x07` +
    `\x1b]7501;state=${agent.agent_status}:app=codex:title=${Buffer.from(title).toString('base64')}\x07`;
}

// Android が全画面のスワイプを上下キーに変換せずホイールで送れるようにする。
// latin1 で入力を扱い、途中で分割された UTF-8 も同じバイト列で転送する。
export function mobileInput(send, viewport) {
  let pending = '', timeout, pasting = false;
  function read(bytes, flush = false) {
    clearTimeout(timeout);
    const data = pending + bytes.toString('latin1');
    pending = '';
    let start = 0;
    function forward(end) {
      if (end > start) {
        const bytes = Buffer.from(data.slice(start, end), 'latin1').toString('base64');
        send({ type: 'terminal.input', bytes });
      }
    }
    for (let i = data.indexOf('\x1b'); i !== -1; i = data.indexOf('\x1b', i + 1)) {
      const rest = data.slice(i);
      const marker = pasting ? '\x1b[201~' : '\x1b[200~';
      if (rest.startsWith(marker)) {
        pasting = !pasting;
        continue;
      }
      // 途中で切れた制御文字列だけ待つ。単独の Esc も必ず転送する。
      const partial = !pasting && /^\x1b\[(?:<[\d;]{0,24}|[56])$/.test(rest);
      if (!flush && (marker.startsWith(rest) || partial)) {
        pending = rest;
        timeout = setTimeout(() => read(Buffer.alloc(0), true), 70);
        break;
      }
      if (pasting) continue;
      const match = /^\x1b\[(?:<(\d+);\d+;\d+([Mm])|([56])~)/.exec(rest);
      if (!match) continue;
      forward(i);
      start = i + match[0].length;
      const [, button, action, page] = match;
      if (page) {
        const lines = Math.max(1, viewport().rows - 1);
        send({ type: 'terminal.scroll', direction: page === '5' ? 'up' : 'down', lines, source: 'page_key' });
      } else if (action === 'M' && (button === '64' || button === '65')) {
        // 座標を省くと Herdr は左上に送る。Codex の固定見出しと下の入力欄を避けて本文に送る。
        const { cols, rows } = viewport();
        send({
          type: 'terminal.scroll', direction: button === '64' ? 'up' : 'down', lines: 3, source: 'wheel',
          column: Math.floor(cols / 2), row: Math.floor(rows / 3),
        });
      }
    }
    forward(data.length - pending.length);
  }
  function reset() {
    clearTimeout(timeout);
    pending = '';
    pasting = false;
  }
  return { read, reset };
}

function connectMobile(herdr, session, socket, pane, terminal, idleSize) {
  const core = path.join(process.env.LOCALAPPDATA, 'Programs', 'herdr-core', 'hc.exe');
  let controller, closing, watcher, retry, desktopRect;
  let cols, rows, ready = false, needsFullFrame = true, stopped = false;
  let input = Promise.resolve();

  // ウィンドウを閉じた端末には Core が待機時のサイズを再設定する。
  function release() {
    const child = controller;
    controller = undefined;
    ready = false;
    mobile.reset();
    process.stdin.pause();
    if (child?.stdin.writable) {
      closing = child;
      // PC でまだ表示していないタブには、Herdr が寸法を戻すクライアントがいない。
      if (desktopRect) child.stdin.write(JSON.stringify({ type: 'terminal.resize', cols: desktopRect.width, rows: desktopRect.height }) + '\n');
      child.stdin.end('{"type":"terminal.release"}\n');
    }
    desktopRect = undefined;
  }

  const viewing = () => cols && rows && (cols !== idleSize[0] || rows !== idleSize[1]);
  function onSize(size) {
    if (!size?.cols || !size.rows) return;
    if (size.cols === cols && size.rows === rows) return;
    ({ cols, rows } = size);
    if (!viewing()) {
      release();
      return;
    }
    if (controller) {
      // 同じ接続でリサイズすると入力順序と編集中の下書きが保たれる。
      needsFullFrame = true;
      controller.stdin.write(JSON.stringify({ type: 'terminal.resize', cols, rows }) + '\n');
      return;
    }
    if (!closing) open();
  }
  function open() {
    needsFullFrame = true;
    const child = spawn(herdr, ['--session', session, 'terminal', 'session', 'control', terminal,
      '--cols', String(cols), '--rows', String(rows)], { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true });
    controller = child;
    request(socket, 'pane.layout', { pane_id: pane }).then(({ layout }) => {
      if (controller === child) desktopRect = layout.panes.find(p => p.pane_id === pane)?.rect;
    }).catch(() => {});
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
    lines.on('line', line => {
      if (controller !== child) return;
      const frame = JSON.parse(line);
      if (frame.type !== 'terminal.frame' || frame.width !== cols || frame.height !== rows) return;
      if (needsFullFrame && !frame.full) return;
      if (frame.full) {
        // Core の画面が変わってから到着した古い差分を残さず、同じ行数で描き直す。
        process.stdout.write('\x1b[?1049h\x1b[0m\x1b[r\x1b[2J\x1b[H\x1b[?2004h\x1b[?1000h\x1b[?1006h');
        needsFullFrame = false;
      }
      if (!process.stdout.write(Buffer.from(frame.bytes, 'base64'))) {
        child.stdout.pause();
        process.stdout.once('drain', () => child.stdout.resume());
      }
      if (!ready) {
        ready = true;
        process.stdin.resume();
      }
    });
    const closed = () => {
      if (controller !== child) return;
      controller = undefined;
      ready = false;
      mobile.reset();
      process.stdin.pause();
      process.stdout.write('\x1b[0m\x1b[2J\x1b[H接続が終了しました。受信箱から開き直してください。\r\n');
    };
    child.stdin.on('error', closed);
    child.on('error', closed);
    child.once('close', () => {
      closed();
      if (closing === child) {
        closing = undefined;
        if (!stopped && viewing()) open();
      }
    });
  }

  const mobile = mobileInput(command => {
    const child = controller;
    if (!child || !ready) return;
    // ペインで Codex が終了した後のシェルには、スマホに残っている入力を送らない。
    input = input.then(async () => {
      if (child !== controller) return;
      const { agent } = await request(socket, 'agent.get', { target: pane });
      if (child !== controller || agent.terminal_id !== terminal || agent.agent?.toLowerCase() !== 'codex') return;
      await new Promise((resolve, reject) => {
        child.stdin.write(JSON.stringify(command) + '\n', error => error ? reject(error) : resolve());
      });
    }).catch(() => { if (child === controller) release(); });
  }, () => ({ cols, rows }));

  function watchSize() {
    watcher = spawn(core, ['events', '--terminal', process.env.HC_TERMINAL_ID, '--json'],
      { stdio: ['ignore', 'pipe', 'ignore'], windowsHide: true });
    const lines = createInterface({ input: watcher.stdout, crlfDelay: Infinity });
    lines.on('line', line => {
      if (stopped) return;
      const e = JSON.parse(line);
      if (e.terminals) onSize(e.terminals[0]);
      else if (e.params?.type === 'size') onSize(e.params.data);
    });
    watcher.on('error', () => {});
    watcher.once('close', () => {
      release();
      cols = rows = undefined;
      if (!stopped) retry = setTimeout(watchSize, 1000);
    });
  }

  process.stdin.setRawMode(true);
  process.stdin.on('data', mobile.read);
  process.stdin.pause();
  watchSize();
  return () => {
    stopped = true;
    clearTimeout(retry);
    watcher?.kill();
    release();
    process.stdin.off('data', mobile.read);
    process.stdin.setRawMode(false);
    process.stdout.write('\x1b[?1006l\x1b[?1000l\x1b[?2004l\x1b[?1049l\x1b[?25h');
  };
}

async function view(herdr, session, socket, pane, terminal) {
  process.chdir(process.env.USERPROFILE);
  const idleSize = process.stdout.getWindowSize();
  let disconnect;
  let lastReport;
  const subscriptions = [{ type: 'pane.agent_status_changed', pane_id: pane },
    { type: 'pane.agent_detected' }, { type: 'pane.closed' }, { type: 'pane.exited' },
    { type: 'tab.renamed' }, { type: 'tab.closed' }, { type: 'workspace.closed' }];
  try {
    for (;;) {
      try {
        // 購読開始の応答を受けてから初期値を読む。接続中に起きた変更も取りこぼさない。
        for await (const _event of replies(socket, 'events.subscribe', { subscriptions })) {
          const { agent } = await request(socket, 'agent.get', { target: pane });
          if (agent.terminal_id !== terminal || agent.agent?.toLowerCase() !== 'codex') return;
          const nextReport = report(agent, session);
          if (nextReport !== lastReport) {
            process.stdout.write(nextReport);
            lastReport = nextReport;
          }
          disconnect ??= connectMobile(herdr, session, socket, pane, terminal, idleSize);
        }
        return;
      } catch (error) {
        if (['agent_not_found', 'pane_not_found', 'not_found', 'ENOENT', 'ECONNRESET', 'EPIPE'].includes(error.code)) return;
        if (error.code !== 'events_lost') throw error;
        await delay(100);
      }
    }
  } finally {
    disconnect?.();
  }
}

if (import.meta.main) {
  try {
    if (process.argv[2] === 'sync') await sync();
    else if (process.argv[2] === 'view') await view(...process.argv.slice(3));
    else throw new Error('起動方法が不明です。');
  } catch (error) {
    console.error('Codex の受信箱連携に失敗しました:', error.code ?? error.message);
    process.exitCode = 1;
  }
}
