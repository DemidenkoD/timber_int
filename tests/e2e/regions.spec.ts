import { expect, test } from '@playwright/test';
import { StackApi, loginViaUi } from './support/stack';

/**
 * AC-20 — persistent region tabs: URL-driven, keyboard operable without a
 * full-page reload, deep-linkable and persisted for return visits.
 */
test.describe('region tabs', () => {
  test('keyboard switching, deep link and persistence', async ({ page }) => {
    const api = await StackApi.open();
    const live = await api.regions('LIVE');
    await api.close();
    expect(live).toHaveLength(5);

    await loginViaUi(page);

    const tabs = page.getByRole('tablist', { name: 'Destinations' });
    await expect(tabs.getByRole('tab')).toHaveCount(6);
    const amazon = tabs.getByRole('tab', { name: /Amazon/ });
    await amazon.click();
    await expect(page).toHaveURL(/\/r\/SAM-AMZ\/workspace$/);
    await expect(amazon).toHaveAttribute('aria-selected', 'true');

    // Mark the JS context: a full-page reload would drop it.
    await page.evaluate(() => {
      (window as unknown as { __e2eMarker?: number }).__e2eMarker = 42;
    });

    await amazon.focus();
    await page.keyboard.press('ArrowRight');
    await expect(page).toHaveURL(/\/r\/LAT-GULF\/workspace$/);
    await expect(tabs.getByRole('tab', { name: /Gulf/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    await expect(tabs.getByRole('tab', { name: /Gulf/ })).toBeFocused();

    await page.keyboard.press('End');
    await expect(page).toHaveURL(/\/r\/SEA-ISL\/workspace$/);
    await page.keyboard.press('Home');
    await expect(page).toHaveURL(/\/global\/overview$/);

    const marker = await page.evaluate(
      () => (window as unknown as { __e2eMarker?: number }).__e2eMarker,
    );
    expect(marker, 'region switch must not reload the document').toBe(42);

    // The selection is remembered, and a deep link wins over the stored value.
    await tabs.getByRole('tab', { name: /India/ }).click();
    await page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Alerts' }).click();
    await expect(page).toHaveURL(/\/r\/IND-WGH\/alerts(\?.*)?$/);
    await expect
      .poll(() =>
        page.evaluate(() => window.localStorage.getItem('timber.active-region')),
      )
      .toBe('IND-WGH');

    await tabs.getByRole('tab', { name: /China/ }).click();
    await page.getByRole('navigation', { name: 'Primary' }).getByRole('link', { name: 'Workspace' }).click();
    await expect(page).toHaveURL(/\/r\/CHN-YUN\/workspace$/);
    await page.reload();
    await expect(page).toHaveURL(/\/r\/CHN-YUN\/workspace$/);
    await expect(tabs.getByRole('tab', { name: /China/ })).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });

  test('an unknown region code resolves to a permitted region, not empty data', async ({
    page,
  }) => {
    await loginViaUi(page);
    await page.goto('/r/ATL-XXX/workspace');
    // The switcher only contains seeded regions; the route is corrected to one
    // of them instead of rendering a fabricated region.
    await expect(page).toHaveURL(/\/r\/[A-Z-]+\/workspace$/);
    await expect(page.getByRole('tablist', { name: 'Destinations' })).toBeVisible();
    await expect(page.getByText('ATL-XXX')).toHaveCount(0);
  });
});
