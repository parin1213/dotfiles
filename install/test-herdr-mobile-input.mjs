import assert from 'node:assert/strict';
import test from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { existsSync } from 'node:fs';
import { mobileInput, inboxName, report, withInboxFolder } from '../home/AppData/Local/herdr-mobile/codex-inbox.mjs';

const up = '\x1b[<64;4;9M', down = '\x1b[<65;4;9M';

function phone(viewport = () => ({ cols: 40, rows: 20 })) {
  const events = [];
  const { read, reset } = mobileInput(event => events.push(event), viewport);
  const write = data => read(Buffer.from(data));
  const input = () => Buffer.concat(events.map(event => {
    assert.equal(event.type, 'terminal.input');
    return Buffer.from(event.bytes, 'base64');
  }));
  return { write, reset, events, input };
}

test('スワイプは入力履歴を動かさず出力を上下にスクロールする', () => {
  for (let i = 1; i < up.length; i++) {
    const p = phone();
    p.write(up.slice(0, i));
    p.write(up.slice(i) + down);
    assert.deepEqual(p.events, [
      { type: 'terminal.scroll', direction: 'up', lines: 3, source: 'wheel', column: 20, row: 6 },
      { type: 'terminal.scroll', direction: 'down', lines: 3, source: 'wheel', column: 20, row: 6 },
    ]);
  }
});

test('実機の縦画面とリサイズ後の横画面でホイールを本文に送る', () => {
  let view = { cols: 45, rows: 36 };
  const p = phone(() => view);
  p.write('\x1b[<64;1;1M');
  view = { cols: 99, rows: 16 };
  p.write('\x1b[<65;99;16M');
  assert.deepEqual(p.events.map(({ column, row }) => [column, row]), [[22, 12], [49, 5]]);
});

test('本物の上下キー、改行、日本語は分割されても元のまま届く', () => {
  const p = phone();
  const bytes = Buffer.from('確認\x1b[A\x1b[B\x1bOA\x1bOB\r');
  for (const byte of bytes) p.write([byte]);
  assert.deepEqual(p.input(), bytes);
});

test('入力とホイールの順序を保ち、タップを文字として送らない', () => {
  const p = phone();
  p.write('あ' + up + '\x1b[<0;2;3M\x1b[<0;2;3m' + 'い');
  assert.deepEqual(p.events.map(e => e.bytes ? Buffer.from(e.bytes, 'base64').toString() : e.direction),
    ['あ', 'up', 'い']);
});

test('貼り付け中のエスケープシーケンスを操作として解釈しない', () => {
  const p = phone();
  const bytes = Buffer.from('\x1b[200~本文' + up + '\x1b[5~\x1b[201~');
  for (const byte of bytes) p.write([byte]);
  assert.deepEqual(p.input(), bytes);
  p.write(down);
  assert.equal(p.events.at(-1).direction, 'down');
});

test('PageUpとPageDownは画面の高さに合わせて1行残して進む', () => {
  let rows = 20;
  const p = phone(() => ({ cols: 40, rows }));
  p.write('\x1b[5');
  p.write('~');
  rows = 12;
  p.write('\x1b[6~');
  assert.deepEqual(p.events, [
    { type: 'terminal.scroll', direction: 'up', lines: 19, source: 'page_key' },
    { type: 'terminal.scroll', direction: 'down', lines: 11, source: 'page_key' },
  ]);
});

test('Esc単独は届く。切断後に未完の入力を次の接続へ送らない', async () => {
  const p = phone(), closed = phone();
  p.write('\x1b');
  closed.write('\x1b[<64;');
  closed.reset();
  await delay(100);
  assert.deepEqual(p.input(), Buffer.from('\x1b'));
  assert.deepEqual(closed.events, []);
});

const sample = {
  pane_id: 'w26:p1', cwd: 'C:\\work\\notes', agent_status: 'working',
  terminal_title_stripped: 'Androidで表示を確認 | notes',
};

test('受信箱の端末名、端末タイトル、状態通知に同じ作業を表示する', () => {
  const { name, title } = inboxName(sample);
  assert.equal(name, 'w26p1-android');
  assert.equal(title, 'w26:p1 · Androidで表示を確認 · notes');
  const wire = report(sample, 'default');
  assert.ok(wire.startsWith('\x1b]2;' + title + '\x07'));
  assert.ok(wire.endsWith('state=working:app=codex:title=' + Buffer.from(title).toString('base64') + '\x07'));
});

test('作業中と承認待ちで名前は変わらず、状態だけが変わる', () => {
  const blocked = { ...sample, agent_status: 'blocked',
    terminal_title_stripped: '[ . ] Action Required | ' + sample.terminal_title_stripped };
  assert.deepEqual(inboxName(blocked), inboxName(sample));
  assert.match(report(blocked), /state=blocked/);
  assert.equal(report({ ...sample, agent_status: 'unknown' }), '\x1b]7501;state=clear\x07');
});

test('同じフォルダ・同じ会話名もペインで区別し、英数字がないときはフォルダ名を使う', () => {
  const a = { ...sample, terminal_title_stripped: '動作確認 | notes' };
  assert.equal(inboxName(a).name, 'w26p1-notes');
  assert.equal(inboxName({ ...a, pane_id: 'w26:p2' }).name, 'w26p2-notes');
  assert.equal(inboxName(a, 'side').name, 'w26p1-side-notes');
  assert.equal(inboxName({ ...sample, name: 'manual' }).name, 'w26p1-manual');
});

test('長いタイトルと制御文字を受け取っても端末の制御列を追加しない', () => {
  const a = { ...sample, terminal_title_stripped: '行\n末\x1b]2;test\x07\u009c' + 'a'.repeat(150) };
  const { name, title } = inboxName(a);
  assert.match(name, /^[a-z0-9-]{1,32}$/);
  assert.doesNotMatch(title, /[\x00-\x1f\x7f-\x9f]/);
  assert.ok(Array.from(title).length <= 112);
  assert.equal(report(a).split('\x1b]').length, 3);
});

test('受信箱の先頭に番号と日本語の作業名を置き、同じ作業場所でも見分けられる', () => {
  assert.equal(inboxName(sample).display, '26・Androidで表示を確認');
  assert.equal(inboxName({ ...sample, pane_id: 'w1X:p2' }).display, '1X.2・Androidで表示を確認');
  const label = inboxName({ ...sample, terminal_title_stripped: '予定: A/B ..\\確認?* | notes' }).display;
  assert.doesNotMatch(label, /[<>:"/\\|?*]/);
});

test('登録時だけ短いフォルダを用意し、失敗した場合も空のフォルダを片付ける', async () => {
  let used;
  const { display } = inboxName(sample);
  const result = await withInboxFolder(display, async folder => {
    assert.ok(existsSync(folder));
    assert.equal(folder.split('/').at(-1), display);
    assert.ok(!folder.includes('\\'));
    used = folder;
    return 123;
  });
  assert.equal(result, 123);
  assert.ok(!existsSync(used));
  await assert.rejects(withInboxFolder(display, async folder => {
    used = folder;
    throw new Error('登録失敗');
  }), /登録失敗/);
  assert.ok(!existsSync(used));
  await assert.rejects(withInboxFolder('../other', async () => assert.fail()), /パス/);
});
