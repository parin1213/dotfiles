import assert from 'node:assert/strict';
import test from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import { mobileInput } from '../home/AppData/Local/herdr-mobile/codex-inbox.mjs';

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
