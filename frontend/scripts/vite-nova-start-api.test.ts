import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
  acquireLock,
  apiBaseRefusal,
  isGitWorktree,
  isLockStale,
  LOCK_PATH,
  releaseLock,
  scriptFailure,
  startRefusal,
} from './vite-nova-start-api';

describe('scriptFailure', () => {
  it('carries the reason the stop script gave, not only its exit code (#1304)', () => {
    const said =
      'Nova: port 8000 -- Windows lists no listener, but the API answers /livez as PID 41 (parent 7)\r\n' +
      'Nova: port 8000 STILL answers after stopping PID 41 -- the old process is still serving. Close it by hand.\r\n\r\n';
    expect(scriptFailure('scripts/Stop-NovaPorts.ps1', 1, said)).toBe(
      'scripts/Stop-NovaPorts.ps1 exited 1: Nova: port 8000 STILL answers after stopping PID 41 -- the old process is still serving. Close it by hand.',
    );
  });

  it('is the exit code alone when the script said nothing', () => {
    expect(scriptFailure('scripts/Stop-NovaPorts.ps1', 1, ' \r\n')).toBe('scripts/Stop-NovaPorts.ps1 exited 1');
  });
});

const TEST_LOCK_PATH = path.join(
  os.tmpdir(),
  `nova-vite-start-api-${process.pid}.lock`,
);

describe('acquireLock / releaseLock', () => {
  beforeEach(() => {
    expect(TEST_LOCK_PATH).not.toBe(LOCK_PATH);
    fs.rmSync(TEST_LOCK_PATH, { force: true });
  });

  afterEach(() => {
    fs.rmSync(TEST_LOCK_PATH, { force: true });
  });

  it('coalesces a concurrent restart into exactly one holder', () => {
    // Simulates the manual "Start API" button racing browser auto-heal —
    // only one of the two POSTs may proceed at a time (see PROBLEM_LOG
    // 2026-07-23: unlocked concurrent restarts caused WinError 10048).
    expect(acquireLock(TEST_LOCK_PATH)).toBe(true);
    expect(fs.existsSync(TEST_LOCK_PATH)).toBe(true);
    expect(acquireLock(TEST_LOCK_PATH)).toBe(false);
    releaseLock(TEST_LOCK_PATH);
    expect(acquireLock(TEST_LOCK_PATH)).toBe(true);
    releaseLock(TEST_LOCK_PATH);
  });

  it('steals a stale lock left by a crashed process', () => {
    fs.mkdirSync(path.dirname(TEST_LOCK_PATH), { recursive: true });
    fs.writeFileSync(TEST_LOCK_PATH, JSON.stringify({ pid: 999999, ts: Date.now() - 120_000 }));
    expect(acquireLock(TEST_LOCK_PATH)).toBe(true);
    releaseLock(TEST_LOCK_PATH);
  });
});

describe('isLockStale', () => {
  it('is not stale when timestamp is recent', () => {
    const now = 1_000_000;
    const raw = JSON.stringify({ pid: 123, ts: now - 1000 });
    expect(isLockStale(raw, now, 60_000)).toBe(false);
  });

  it('is stale once the age exceeds the staleness window', () => {
    const now = 1_000_000;
    const raw = JSON.stringify({ pid: 123, ts: now - 61_000 });
    expect(isLockStale(raw, now, 60_000)).toBe(true);
  });

  it('treats unreadable JSON as stale (safe to steal)', () => {
    expect(isLockStale('not json', Date.now())).toBe(true);
  });

  it('treats a missing/non-numeric ts as stale', () => {
    expect(isLockStale(JSON.stringify({ pid: 1 }), Date.now())).toBe(true);
    expect(isLockStale(JSON.stringify({ pid: 1, ts: 'x' }), Date.now())).toBe(true);
  });
});

describe('startRefusal (ADR 021: never start an API from a worktree or without .env)', () => {
  let root: string;

  beforeEach(() => {
    root = fs.mkdtempSync(path.join(os.tmpdir(), 'nova-start-api-root-'));
  });

  afterEach(() => {
    fs.rmSync(root, { recursive: true, force: true });
  });

  it('allows the main checkout with a .env', () => {
    fs.mkdirSync(path.join(root, '.git'));
    fs.writeFileSync(path.join(root, '.env'), 'IBKR_ENABLED=true');
    expect(isGitWorktree(root)).toBe(false);
    expect(startRefusal(root)).toBeNull();
  });

  it('refuses a git worktree even when it has a .env', () => {
    fs.writeFileSync(path.join(root, '.git'), 'gitdir: C:/Nova/.git/worktrees/agent-x');
    fs.writeFileSync(path.join(root, '.env'), 'IBKR_ENABLED=true');
    expect(isGitWorktree(root)).toBe(true);
    expect(startRefusal(root)).toMatch(/git worktree/);
  });

  it('refuses a checkout with no .env and names the path', () => {
    fs.mkdirSync(path.join(root, '.git'));
    const refusal = startRefusal(root);
    expect(refusal).toMatch(/No \.env at/);
    expect(refusal).toContain(path.join(root, '.env'));
  });
});

describe('apiBaseRefusal (a page on another API never restarts :8000)', () => {
  it('allows an unset base and the local :8000 API', () => {
    expect(apiBaseRefusal(undefined)).toBeNull();
    expect(apiBaseRefusal('')).toBeNull();
    expect(apiBaseRefusal('http://127.0.0.1:8000')).toBeNull();
    expect(apiBaseRefusal('http://localhost:8000/')).toBeNull();
  });

  it('refuses a test stack on another port and names it', () => {
    const refusal = apiBaseRefusal('http://127.0.0.1:8010');
    expect(refusal).toMatch(/talks to http:\/\/127\.0\.0\.1:8010/);
  });

  it('refuses a remote API and a malformed base', () => {
    expect(apiBaseRefusal('https://api.example.com')).toMatch(/talks to/);
    expect(apiBaseRefusal('not a url')).toMatch(/is not a URL/);
  });

  it('is part of startRefusal, after the worktree check', () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'nova-start-api-base-'));
    try {
      fs.mkdirSync(path.join(root, '.git'));
      fs.writeFileSync(path.join(root, '.env'), 'IBKR_ENABLED=true');
      expect(startRefusal(root, 'http://127.0.0.1:8000')).toBeNull();
      expect(startRefusal(root, 'http://127.0.0.1:8010')).toMatch(/8010/);
    } finally {
      fs.rmSync(root, { recursive: true, force: true });
    }
  });
});
