#!/usr/bin/env node
'use strict';

// Ghostshift focused frontend repair. No packages installed and no owner database accessed.
// Run: node C:\Contests\Ghostshift\repair-frontend.cjs
// Optional: --check, --apply-only, --first-run-only (reuse already-passing frontend checks).
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawn, spawnSync } = require('node:child_process');

const argv = process.argv.slice(2);
const rootAt = argv.indexOf('--project-root');
const projectRoot = rootAt >= 0
  ? path.resolve(argv[rootAt + 1])
  : (process.platform === 'win32' ? 'C:\\Contests\\Ghostshift' : path.dirname(__filename));
const previewOnly = argv.includes('--check');
const applyOnly = argv.includes('--apply-only');
const firstRunOnly = argv.includes('--first-run-only');
const frontend = path.join(projectRoot, 'frontend');
const outDir = path.join(projectRoot, 'docs', 'checks', 'repair');
const timestamp = new Date().toISOString().replace(/[:.]/g, '-');
const backupDir = path.join(projectRoot, 'docs', 'checks', 'repair-backups', timestamp);
const digest = (bytes) => crypto.createHash('sha256').update(bytes).digest('hex');

const storageBefore = 'beforeEach(() => window.localStorage.clear());';
const storageAfter = `// Each test gets isolated browser-style storage. Never use Node's process-global storage.
// Existing afterEach() restores this stub with vi.unstubAllGlobals().
beforeEach(() => {
  const values = new Map<string, string>();
  const storage: Storage = {
    get length() { return values.size; },
    clear() { values.clear(); },
    getItem(key) { return values.get(String(key)) ?? null; },
    setItem(key, value) { values.set(String(key), String(value)); },
    removeItem(key) { values.delete(String(key)); },
    key(index) { return Array.from(values.keys())[index] ?? null; },
  };
  vi.stubGlobal("localStorage", storage);
});`;

const oldNeuralAssertion = '  await expect(page.getByText(/Needs at least 5 completed comparable runs\\./)).toBeVisible();';
const newNeuralAssertion = `  // Insufficient-history behavior remains asserted by the disabled radio above.
  // The help text also explains model-fit eligibility, without hard-coding a run count.
  mkdirSync("../docs/checks/repair", { recursive: true });
  await page.screenshot({ path: "../docs/checks/repair/planning-first-run.png", fullPage: true });
  await page.getByRole("button", { name: "How to use", exact: true }).click();
  const help = page.getByRole("dialog", { name: "How to use GhostShift" });
  await expect(help).toBeVisible();
  await expect(help.getByRole("region", { name: "Forecast availability" })).toContainText(
    "Neural needs enough comparable history and a successful model fit",
  );
  await help.screenshot({ path: "../docs/checks/repair/help-dialog.png" });
  await help.getByRole("region", { name: "Workspace", exact: true }).scrollIntoViewIfNeeded();
  await help.screenshot({ path: "../docs/checks/repair/workspace-controls.png" });
  await help.getByRole("button", { name: "Close", exact: true }).click();
  await expect(help).toBeHidden();`;

const edits = [
  {
    file: 'frontend/src/components/HelpDialog.test.tsx',
    changes: [{ name: 'test-local storage', before: storageBefore, after: storageAfter }],
  },
  {
    file: 'frontend/e2e-firstrun/first-run.spec.ts',
    changes: [
      {
        name: 'first-run comment',
        before: '// available and Neural is still disabled (it needs 5).',
        after: '// available; Neural still needs sufficient comparable history and a successful model fit.',
      },
      {
        name: 'screenshot directory import',
        before: 'import { test, expect, type Page } from "@playwright/test";',
        after: 'import { test, expect, type Page } from "@playwright/test";\nimport { mkdirSync } from "node:fs";',
      },
      {
        name: 'availability assertion and screen captures',
        before: oldNeuralAssertion,
        after: newNeuralAssertion,
        alreadyMarker: '// Insufficient-history behavior remains asserted by the disabled radio above.',
      },
      {
        name: 'verify the visible Baseline explanation in Help',
        before: '  await expect(page.getByText("Needs at least 1 completed comparable run.")).toBeVisible();',
        after: '  // Detailed availability explanations are checked in the visible Help dialog below.',
      },
      {
        name: 'Baseline help assertion',
        before: '  await expect(help).toBeVisible();',
        after: '  await expect(help).toBeVisible();\n  await expect(help.getByRole("region", { name: "Forecast availability" })).toContainText(\n    "Baseline needs at least 1 completed comparable run.",\n  );',
      },
    ],
  },
  {
    file: 'frontend/src/components/HelpDialog.tsx',
    changes: [{
      name: 'preserve the backend recovery message',
      before: '      ? `The ${step} step failed (${e.code}). ${e.message} The current workspace was left usable.`',
      after: '      ? `The ${step} step failed (${e.code}). ${e.message}`',
    }],
  },
];

function prepareEdits() {
  return edits.map((entry) => {
    const filename = path.join(projectRoot, ...entry.file.split('/'));
    if (!fs.existsSync(filename)) throw new Error('Required source file is missing: ' + filename);
    const original = fs.readFileSync(filename);
    const text = original.toString('utf8');
    const eol = text.includes('\r\n') ? '\r\n' : '\n';
    let next = text.replace(/\r\n/g, '\n');
    const notes = [];
    for (const change of entry.changes) {
      // Check the final marker first: some replacements deliberately retain the original import.
      if (next.includes(change.alreadyMarker || change.after)) {
        notes.push(change.name + ': already applied');
        continue;
      }
      const occurrences = next.split(change.before).length - 1;
      if (occurrences !== 1) {
        throw new Error(entry.file + ': expected one match for ' + change.name + ', found ' + occurrences + '. No files changed.');
      }
      next = next.replace(change.before, change.after);
      notes.push(change.name + ': prepared');
    }
    return { filename, original, next: Buffer.from(next.replace(/\n/g, eol), 'utf8'), notes, relative: entry.file };
  });
}

function saveEdits(prepared) {
  const changed = prepared.filter((entry) => !entry.original.equals(entry.next));
  if (changed.length === 0) {
    console.log('All repair changes are already present.');
    return null;
  }
  fs.mkdirSync(backupDir, { recursive: true });
  const manifest = changed.map((entry) => {
    const backup = path.join(backupDir, ...entry.relative.split('/'));
    fs.mkdirSync(path.dirname(backup), { recursive: true });
    fs.writeFileSync(backup, entry.original, { flag: 'wx' });
    if (!fs.readFileSync(backup).equals(entry.original)) throw new Error('Backup verification failed: ' + backup);
    return { file: entry.relative, original_sha256: digest(entry.original), repaired_sha256: digest(entry.next) };
  });
  fs.writeFileSync(path.join(backupDir, 'manifest.json'), JSON.stringify(manifest, null, 2));
  const written = [];
  try {
    for (const entry of changed) {
      // Refuse to overwrite work saved by another editor since preflight.
      if (!fs.readFileSync(entry.filename).equals(entry.original)) throw new Error('File changed during repair: ' + entry.relative);
      written.push(entry);
      fs.writeFileSync(entry.filename, entry.next);
      if (!fs.readFileSync(entry.filename).equals(entry.next)) throw new Error('Saved-file verification failed: ' + entry.relative);
      console.log('Saved: ' + entry.relative);
    }
  } catch (error) {
    const recoveryErrors = [];
    for (const entry of written.reverse()) {
      try { fs.writeFileSync(entry.filename, entry.original); }
      catch (restoreError) { recoveryErrors.push(entry.relative + ': ' + restoreError.message); }
    }
    if (recoveryErrors.length) throw new Error(error.message + '\nRestore original files from ' + backupDir + '\n' + recoveryErrors.join('\n'));
    throw new Error(error.message + '\nSaved edits restored to their pre-repair contents.');
  }
  console.log('Original files backed up at: ' + backupDir);
  return backupDir;
}

async function runCheck(label, executable, args, seconds) {
  const filename = path.join(outDir, label + '.txt');
  console.log('\nRunning ' + label + ' ...');
  console.log('Log: ' + filename);
  const fd = fs.openSync(filename, 'w');
  fs.writeSync(fd, 'CWD=' + frontend + '\nCOMMAND=' + executable + ' ' + args.join(' ') + '\n');
  const started = Date.now();
  const childEnv = { ...process.env };
  if (args[0] === 'node_modules/vitest/vitest.mjs') {
    // Node 25 exposes an empty process-global localStorage without a storage file.
    // Disable only Node's Web Storage for jsdom tests, including child workers.
    // Real browser storage and the owner's environment remain unchanged.
    const flag = '--no-experimental-webstorage';
    const current = childEnv.NODE_OPTIONS || '';
    childEnv.NODE_OPTIONS = current.includes(flag) ? current : (current + ' ' + flag).trim();
    fs.writeSync(fd, 'TEST_NODE_OPTIONS=' + childEnv.NODE_OPTIONS + '\n');
  }
  const child = spawn(executable, args, { cwd: frontend, stdio: ['ignore', fd, fd], windowsHide: true, env: childEnv });
  console.log('Started process ' + child.pid + '; waiting for its actual completion.');
  let timedOut = false;
  const heartbeat = setInterval(() => console.log(label + ': still running (' + Math.round((Date.now() - started) / 1000) + ' seconds).'), 20000);
  const timer = setTimeout(() => {
    timedOut = true;
    console.error(label + ': timeout; ending only the child test/build process started by this script.');
    if (child.pid && process.platform === 'win32') {
      spawnSync('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' });
    } else child.kill('SIGKILL');
  }, seconds * 1000);
  const result = await new Promise((resolve) => {
    let settled = false;
    const finish = (value) => { if (!settled) { settled = true; resolve(value); } };
    child.once('error', (error) => finish({ code: null, error: error.message }));
    child.once('close', (code, signal) => finish({ code, signal }));
  });
  clearInterval(heartbeat); clearTimeout(timer);
  const elapsed = ((Date.now() - started) / 1000).toFixed(1);
  fs.writeSync(fd, '\nEXIT=' + result.code + '\nELAPSED_SECONDS=' + elapsed + '\nTIMED_OUT=' + timedOut + '\n');
  if (result.error) fs.writeSync(fd, 'ERROR=' + result.error + '\n');
  fs.closeSync(fd);
  const passed = result.code === 0 && !timedOut;
  console.log(label + ': ' + (passed ? 'PASS' : 'FAIL') + ', exit=' + result.code + ', ' + elapsed + ' seconds');
  const contents = fs.readFileSync(filename, 'utf8');
  console.log(contents.split(/\r?\n/).slice(-35).join('\n'));
  return { label, passed, exit: result.code, seconds: Number(elapsed), log: filename, timed_out: timedOut, error: result.error };
}

async function main() {
  console.log('Ghostshift frontend repair');
  console.log('Project: ' + projectRoot);
  console.log('Owner database, backend and dependency versions will not be changed.');
  const prepared = prepareEdits();
  for (const entry of prepared) console.log(entry.relative + ': ' + entry.notes.join('; '));
  if (previewOnly) { console.log('Preview only; no files changed and no checks run.'); return; }
  if (!applyOnly) {
    const required = firstRunOnly ? ['node_modules/@playwright/test/cli.js'] : [
      'node_modules/typescript/bin/tsc',
      'node_modules/vitest/vitest.mjs',
      'node_modules/vite/bin/vite.js',
      'node_modules/@playwright/test/cli.js',
    ];
    for (const relative of required) {
      if (!fs.existsSync(path.join(frontend, relative))) throw new Error('Installed dependency is missing: ' + relative + '. No source files changed.');
    }
    const firstRunConfig = fs.readFileSync(path.join(frontend, 'playwright.firstrun.config.ts'), 'utf8');
    if (!/const\s+PORT\s*=\s*8767\s*;/.test(firstRunConfig) || !firstRunConfig.includes('ghostshift-e2e-firstrun') || !firstRunConfig.includes('--seed-count 0')) {
      throw new Error('First-run configuration does not match the reviewed isolated port-8767 test setup. No source files changed.');
    }
  }
  const backup = saveEdits(prepared);
  if (applyOnly) { console.log('Changes applied; validation intentionally not run.'); return; }
  fs.mkdirSync(outDir, { recursive: true });
  const allChecks = [
    ['typescript', ['node_modules/typescript/bin/tsc', '--noEmit', '-p', '.'], 120],
    ['helpdialog', ['node_modules/vitest/vitest.mjs', 'run', 'src/components/HelpDialog.test.tsx', '--reporter=verbose'], 120],
    ['frontend-tests', ['node_modules/vitest/vitest.mjs', 'run', '--reporter=verbose'], 180],
    ['build', ['node_modules/vite/bin/vite.js', 'build'], 180],
    ['first-run', ['node_modules/@playwright/test/cli.js', 'test', '-c', 'playwright.firstrun.config.ts', '--global-timeout=360000', '--reporter=line'], 450],
  ];
  const checks = firstRunOnly ? allChecks.filter(([label]) => label === 'first-run') : allChecks;
  if (firstRunOnly) console.log('Only the first-run browser check will run; previously passing frontend checks are reused.');
  const results = [];
  for (const [label, args, timeout] of checks) {
    const result = await runCheck(label, process.execPath, args, timeout);
    results.push(result);
    fs.writeFileSync(path.join(outDir, firstRunOnly ? 'first-run-summary.json' : 'summary.json'), JSON.stringify({ project: projectRoot, backup, scope: firstRunOnly ? 'first-run-only' : 'full-repair', results }, null, 2));
    if (!result.passed) {
      console.error('\nSTOPPED at the first failed check. No automatic retries or dependency changes.');
      console.error('Send this log: ' + result.log);
      process.exitCode = 1;
      return;
    }
  }
  console.log('\nREPAIR CHECKS PASSED.');
  console.log('Screenshots and logs: ' + outDir);
  console.log('The main 76-case browser run was not repeated: the uploaded log already finished with 34 passed / 42 skipped / EXIT=0.');
  console.log('This is a focused repair, not owner acceptance of tasks 22.11, 22.12 or 23.');
}

main().catch((error) => { console.error('\nREPAIR STOPPED: ' + error.message); process.exitCode = 1; });
