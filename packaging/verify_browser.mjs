// One real workflow against the running executable. No API mocks or route interception.
import { chromium, expect } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';

const [base, output] = process.argv.slice(2);
if (!base || !output) throw Error('Usage: node packaging/verify_browser.mjs BASE_URL OUTPUT');
mkdirSync(output, { recursive: true });
let launch = { headless: true };
// Local preflight can supply an already available browser without changing CI.
if (process.env.GHOSTSHIFT_BROWSER_MODULE) {
  const { default: browserRuntime } = await import(process.env.GHOSTSHIFT_BROWSER_MODULE);
  launch = { ...launch, executablePath: await browserRuntime.executablePath(), args: browserRuntime.args };
}
const browser = await chromium.launch(launch);
const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
const page = await context.newPage();
const errors = [];
page.on('pageerror', error => errors.push(error.message));
const shots = [];
let passed = false;
async function shot(name) {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: path.join(output, name + '.png') });
  shots.push(name);
}
async function nav(name) {
  await page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name, exact: true }).click();
}
try {
  await page.goto(base + '/#/warehouse');
  await expect(page.getByRole('button', { name: 'Plan a shift', exact: true })).toBeVisible({ timeout: 30000 });
  await shot('windows-idle-1366');
  await page.getByRole('button', { name: 'Plan a shift', exact: true }).click();
  await expect(page.getByRole('radio', { name: /Use Baseline forecast/ })).toBeChecked();
  await shot('windows-planning-1366');
  await page.getByRole('button', { name: 'Create plan and forecasts' }).click();
  await expect(page.getByRole('region', { name: 'Saved plan' })).toBeVisible({ timeout: 30000 });
  await page.getByRole('button', { name: 'Save targets', exact: true }).click();
  await expect(page.getByText('Targets saved.', { exact: true })).toBeVisible();
  await nav('How to use');
  await expect(page.getByRole('region', { name: 'How to use' })).toBeVisible();
  await nav('Warehouse');
  await expect(page.getByRole('region', { name: 'Saved plan' })).toBeVisible();
  await page.getByRole('button', { name: 'Start shift', exact: true }).click();
  await expect(page.getByTestId('status-run-state')).toHaveText('running', { timeout: 30000 });
  await page.getByRole('combobox', { name: /Playback speed/ }).selectOption('500');
  await expect.poll(async () => parseInt((await page.getByTestId('status-processed').textContent()).trim(), 10), { timeout: 30000 }).toBeGreaterThan(0);
  await page.getByRole('button', { name: 'Pause', exact: true }).click();
  await expect(page.getByTestId('status-run-state')).toHaveText('paused', { timeout: 15000 });
  await shot('windows-paused-1366');
  await page.setViewportSize({ width: 1867, height: 827 });
  await shot('windows-paused-1867');
  await page.getByRole('button', { name: 'Start fresh / Restore', exact: true }).click();
  const controls = page.getByRole('complementary', { name: 'Start fresh and restore' });
  await expect(controls.getByRole('button', { name: 'Start fresh', exact: true })).toBeDisabled();
  await controls.getByRole('button', { name: 'Close workspace controls' }).click();
  await nav('How to use');
  await nav('Warehouse');
  await expect(page.getByTestId('status-run-state')).toHaveText('paused', { timeout: 15000 });
  await page.getByTestId('warehouse-banner').getByRole('button', { name: 'Finish shift now', exact: true }).click();
  await expect(page.locator('section[aria-label="Warehouse"]')).toHaveAttribute('data-state', 'completed', { timeout: 60000 });
  await page.getByRole('link', { name: 'View results', exact: true }).click();
  await expect(page.getByRole('heading', { level: 2, name: 'Results' })).toBeVisible();
  await expect(page.getByTestId('card-completion')).toBeVisible();
  await shot('windows-results-1867');
  await nav('History');
  await expect(page.getByRole('heading', { level: 2, name: 'History' })).toBeVisible();
  await expect(page.getByText(/Using \d+ of 20 comparable runs/)).toBeVisible();
  await shot('windows-history-1867');
  await nav('How to use');
  await expect(page.getByRole('heading', { level: 2, name: 'How to use GhostShift' })).toBeVisible();
  await shot('windows-guide-1867');
  await nav('Warehouse');
  await expect(page.getByRole('button', { name: 'Plan next shift', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Plan next shift', exact: true }).click();
  await expect(page.getByText('Step 1 of 3: Choose targets', { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole('button', { name: 'Start fresh / Restore', exact: true })).toBeInViewport({ ratio: 1 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  expect(overflow).toBe(false);
  await shot('windows-planning-390');
  expect(errors).toEqual([]);
  passed = true;
  console.log('PACKAGED BROWSER WORKFLOW PASSED: real API, planning/save, guide round trips, pause, paused Finish, Results, History, desktop/mobile access.');
} finally {
  if (!passed) await page.screenshot({ path: path.join(output, 'browser-failure.png') }).catch(() => {});
  writeFileSync(path.join(output, 'browser-verification.json'), JSON.stringify({ errors, screenshots: shots, simulatedApiResponses: false }, null, 2));
  await browser.close();
}
