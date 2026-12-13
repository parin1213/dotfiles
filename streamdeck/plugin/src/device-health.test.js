import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { writeDeviceHealth } from './device-health.js';

test('接続状態を読み取り可能なファイルへ更新する', () => {
  const dir = mkdtempSync(join(tmpdir(), 'streamdeck-health-'));
  try {
    const file = join(dir, 'state', 'health.json');
    const device = { id: '00000000000000000000000000000001', type: 9, isConnected: true };
    writeDeviceHealth(file, [device], 54004, 100000);
    assert.deepEqual(JSON.parse(readFileSync(file, 'utf8')), {
      parentPid: 54004, observedAt: 100000,
      devices: [{ id: device.id, type: 9, connected: true }],
    });
    device.isConnected = false;
    writeDeviceHealth(file, [device], 54004, 110000);
    assert.equal(JSON.parse(readFileSync(file, 'utf8')).devices[0].connected, false);
    writeDeviceHealth(file, [], 55000, 120000);
    assert.deepEqual(JSON.parse(readFileSync(file, 'utf8')).devices, []);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
