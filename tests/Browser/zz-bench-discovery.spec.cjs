const { test, expect } = require('@playwright/test');

test('bench discovery keeps Stop available while discovery is pending', async ({ page }) => {
  await page.goto('/login');
  await page.getByLabel('Email', { exact: true }).fill('browser@example.invalid');
  await page.getByLabel('Password', { exact: true }).fill('synthetic-browser-password-42');
  await page.getByRole('button', { name: 'Log in', exact: true }).click();
  await expect(page).toHaveURL(/\/bench$/);
  const discovery = page.getByRole('region', { name: 'Miner discovery' });
  await expect(discovery.getByRole('status')).toContainText('Save a reviewed range');
  await expect(discovery.getByRole('button', { name: 'Rescan' })).toHaveCount(0);

  await page.getByRole('link', { name: 'Network settings', exact: true }).click();
  await page.getByLabel('Miner address or range').fill('192.0.2.0/28');
  await page.getByRole('checkbox', { name: /reviewed this miner network/ }).check();
  await page.getByRole('button', { name: 'Save settings' }).click();
  await expect(page.getByRole('status')).toContainText('Settings saved.');

  await page.getByRole('link', { name: 'Bench', exact: true }).click();
  const scanning = discovery.getByRole('status').filter({ hasText: 'Scanning the reviewed miner network' });
  await expect(scanning).toBeVisible();
  await expect(discovery.getByRole('button', { name: 'Rescan' })).toBeDisabled();
  const address = page.getByLabel('Exact miner IPv4 address');
  await address.fill('192.0.2.8');
  const addressUpdate = page.waitForResponse(response => response.request().headers()['x-livewire'] !== undefined
    && response.request().postData()?.includes('192.0.2.8'));
  await address.blur();
  await addressUpdate;
  await page.getByLabel('Physical bench slot').selectOption({ index: 1 });
  await expect(page.getByRole('checkbox', { name: /authorize the test/ })).toHaveCount(0);
  const start = page.getByRole('button', { name: 'Start', exact: true });
  await expect(start).toBeEnabled();
  await start.evaluate(button => button.form.addEventListener('submit', () => { window.submitted = true; }));
  await page.getByLabel('Owner', { exact: true }).press('Enter');
  expect(await page.evaluate(() => window.submitted)).toBeUndefined();
  await start.press('Enter');
  const stop = page.getByRole('button', { name: 'Stop test', exact: true });
  await expect(stop).toBeEnabled();
  await stop.click();
  await expect(page.getByRole('status').filter({ hasText: 'Stop requested.' })).toBeVisible();
  await expect(stop).toHaveCount(0);
  await expect(scanning).toBeVisible();
});
