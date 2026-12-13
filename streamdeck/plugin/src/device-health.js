import { mkdirSync, renameSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';

// SDK の接続状態を外部の監視へ渡す。アプリのログのフラッシュを待たずに切断を検出する。
export function writeDeviceHealth(file, devices, parentPid = process.ppid, now = Date.now()) {
  const snapshot = {
    observedAt: now,
    parentPid,
    devices: [...devices].map((device) => ({ id: device.id, type: device.type, connected: device.isConnected })),
  };
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(`${file}.tmp`, JSON.stringify(snapshot));
  renameSync(`${file}.tmp`, file);
}
