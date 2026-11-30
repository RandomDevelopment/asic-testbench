const { test, expect } = require('@playwright/test');

test('first-run setup validates, survives a new browser session, and locks after launch', async ({ page, browser }) => {
  const continueSetup = () => page.getByRole('button', { name: 'Continue', exact: true }).click();
  await page.goto('/bench');
  await expect(page).toHaveURL(/\/onboarding$/);
  await expect(page.getByRole('heading', { name: 'First-run setup' })).toBeVisible();
  await expect(page.getByText(/Open access gives anyone/)).toBeVisible();
  await page.getByRole('radio', { name: 'Keep access open' }).check();
  await continueSetup();
  await expect(page.getByRole('heading', { name: 'Site and timezone' })).toBeVisible();
  await page.getByLabel('Site name').fill('Onboarding bench');
  await page.getByLabel('Site timezone').fill('bad-timezone');
  await continueSetup();
  await expect(page.getByText('The timezone field must be a valid timezone.').first()).toBeVisible();

  const restarted = await browser.newContext({ baseURL: new URL(page.url()).origin });
  try {
    const freshPage = await restarted.newPage();
    await freshPage.goto('/bench');
    await expect(freshPage.getByRole('heading', { name: 'Site and timezone' })).toBeVisible();
    await freshPage.getByText('Restart setup', { exact: true }).click();
    await freshPage.getByRole('button', { name: 'Discard setup and restart' }).click();
    await expect(freshPage.getByRole('heading', { name: 'Access and administrator' })).toBeVisible();
  } finally {
    await restarted.close();
  }

  await page.reload();
  await page.getByRole('radio', { name: 'Require a password' }).check();
  await page.getByLabel('Administrator email').fill('browser@example.invalid');
  await page.getByLabel('Password, at least 16 characters', { exact: true }).fill('synthetic-browser-password-42');
  await page.getByLabel('Confirm password', { exact: true }).fill('wrong-password-for-confirmation');
  await continueSetup();
  await expect(page.getByText('The password field confirmation does not match.').first()).toBeVisible();
  await page.getByLabel('Password, at least 16 characters', { exact: true }).fill('synthetic-browser-password-42');
  await page.getByLabel('Confirm password', { exact: true }).fill('synthetic-browser-password-42');
  await continueSetup();
  await expect(page).toHaveURL(/\/login$/);
  await page.getByLabel('Email', { exact: true }).fill('browser@example.invalid');
  await page.getByLabel('Password', { exact: true }).fill('synthetic-browser-password-42');
  await page.getByRole('button', { name: 'Log in', exact: true }).click();

  await expect(page.getByRole('heading', { name: 'Site and timezone' })).toBeVisible();
  if (await page.getByLabel('Existing site').count()) {
    await page.getByLabel('Existing site').selectOption('');
  }
  await page.getByLabel('Site name').fill('Onboarding bench');
  await page.getByLabel('Site timezone').fill('America/Chicago');
  await continueSetup();

  await expect(page.getByRole('heading', { name: 'Miner network' })).toBeVisible();
  await page.getByRole('link', { name: 'Back', exact: true }).click();
  await expect(page.getByLabel('Site name')).toHaveValue('Onboarding bench');
  await expect(page.getByLabel('Site timezone')).toHaveValue('America/Chicago');
  await continueSetup();
  await expect(page.getByRole('heading', { name: 'Miner network' })).toBeVisible();
  await page.getByLabel('Miner address or range').fill('192.0.2.7-192.0.2.3');
  await page.getByRole('checkbox', { name: /reviewed this miner network/ }).check();
  await continueSetup();
  await expect(page.getByText(/end address must be greater/).first()).toBeVisible();
  await page.getByLabel('Miner address or range').clear();
  await continueSetup();

  await expect(page.getByRole('heading', { name: 'Bench slots' })).toBeVisible();
  await page.getByLabel('Slot names').fill('Position 1\nPosition 2');
  await continueSetup();
  await expect(page.getByRole('heading', { name: 'Default profile and firmware' })).toBeVisible();
  await continueSetup();
  await expect(page.getByRole('heading', { name: 'Printer' })).toBeVisible();
  await continueSetup();
  await expect(page.getByRole('heading', { name: 'Update policy' })).toBeVisible();
  await continueSetup();
  await expect(page.getByRole('heading', { name: 'Review and launch' })).toBeVisible();
  await expect(page.getByRole('progressbar', { name: 'Setup progress' })).toHaveAttribute('value', '8');
  await expect(page.getByRole('list', { name: 'New slots' }).getByRole('listitem')).toHaveText(['Position 1', 'Position 2']);
  await expect(page.getByRole('region', { name: 'Site', exact: true }).locator('dd')).toHaveText(['Onboarding bench', 'America/Chicago']);

  await Promise.all([
    ['Access', 'Access and administrator'],
    ['Site', 'Site and timezone'],
    ['Miner network', 'Miner network'],
    ['Slots', 'Bench slots'],
    ['Profile and firmware', 'Default profile and firmware'],
    ['Printer', 'Printer'],
    ['Updates', 'Update policy'],
  ].map(async ([section, step]) => {
    const link = page.getByRole('link', { name: `Edit ${section}`, exact: true });
    const response = await page.request.get(await link.getAttribute('href'));
    expect(response.ok()).toBeTruthy();
    expect(await response.text()).toContain(`<h3 id="setup-step">${step}</h3>`);
  }));
  await page.getByRole('link', { name: 'Edit Access', exact: true }).click();
  await expect(page.getByText(/Password protection is active/)).toBeVisible();
  await page.getByRole('link', { name: 'Return to review' }).click();
  await page.getByRole('link', { name: 'Edit Site', exact: true }).click();
  await page.getByLabel('Site name').fill('Reviewed bench');
  await continueSetup();
  await expect(page.getByRole('heading', { name: 'Review and launch' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Site', exact: true }).locator('dd')).toHaveText(['Reviewed bench', 'America/Chicago']);
  await expect(page.getByRole('list', { name: 'New slots' }).getByRole('listitem')).toHaveText(['Position 1', 'Position 2']);
  await page.getByRole('checkbox', { name: 'I have reviewed these settings.' }).check();
  await page.getByRole('button', { name: 'Launch bench' }).click();
  await expect(page).toHaveURL(/\/bench$/);
  await expect(page.getByRole('heading', { name: 'Bench', exact: true })).toBeVisible();
  await expect(page.getByText('No runs recorded.')).toBeVisible();
  await expect(page.getByLabel('Physical bench slot').locator('option')).toHaveText(['Select a slot', 'Position 1', 'Position 2']);
  await expect(page.getByLabel('Duration in minutes')).toHaveValue('30');
  await expect(page.getByRole('button', { name: 'Start', exact: true })).toBeDisabled();
  await expect(page.getByText(/Open access gives anyone/)).toHaveCount(0);
  expect((await page.request.get('/onboarding')).status()).toBe(404);
  await page.getByRole('link', { name: 'Settings', exact: true }).click();
  await expect(page.getByLabel('Site name')).toHaveValue('Reviewed bench');
  await page.getByRole('link', { name: 'Bench slots', exact: true }).click();
  await page.getByLabel('Position 2', { exact: true }).fill('Position 3');
  await page.getByRole('button', { name: 'Save settings' }).click();
  await expect(page.getByLabel('Position 3', { exact: true })).toHaveValue('Position 3');
});
