const { chromium } = require('playwright');
const fs = require('fs');

const url = process.env.DEMO_URL || 'http://127.0.0.1:18081';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.setDefaultTimeout(1_200_000);
await page.goto(url, { waitUntil: 'networkidle' });

async function clickStep(name) {
  await page.getByRole('button', { name }).click();
  await page.getByRole('status').getByText(/Running against the live local database/).waitFor().catch(() => {});
  await page.getByRole('status').getByText(/Operation completed|PASS —|Presentation complete/).waitFor();
}

await clickStep('1 · Load initial events');
await clickStep('2 · Prepare Cold storage');
await page.screenshot({ path: 'artifacts/before-archive.png', fullPage: true });
await clickStep('3 · Preview eligible events');
await page.getByLabel('Pause after first copy').check();
await clickStep('4 · Archive at T0');
await page.getByText(/Paused after Copy/).waitFor();
await page.getByText('12 records').first().waitFor();
await page.getByText('2 records').first().waitFor();
await page.getByLabel('Customer').selectOption({ label: 'All' });
await page.getByLabel('Interval').selectOption({ label: 'Full history' });
await page.getByRole('button', { name: 'Run query' }).click();
await page.getByText(/12 distinct records/).waitFor();
await clickStep('4 · Resume archive');
await page.getByText('8 records').first().waitFor();
await page.getByRole('button', { name: 'Refresh' }).click();
await clickStep('5 · Advance one day and add 2 events');
await clickStep('6 · Archive at T1');
await clickStep('7 · Compare queries');

await page.getByLabel('Customer').selectOption({ label: 'C001' });
await page.getByLabel('Interval').selectOption({ label: 'Last 72 hours' });
await page.getByRole('button', { name: 'Run query' }).click();
await page.getByText(/Hot only · 4 distinct records/).waitFor();
await page.getByLabel('Interval').selectOption({ label: 'Full history' });
await page.getByRole('button', { name: 'Run query' }).click();
await page.getByText(/Hot \+ Cold with deduplication · 7 distinct records/).waitFor();
await clickStep('8 · Verify integrity');
await page.getByText(/PASS — 14 distinct IDs/).waitFor();
await page.screenshot({ path: 'artifacts/final-summary.png', fullPage: true });
console.log('PASS browser workflow: steps 1–8, 4 recent, 7 full-history');
await browser.close();
