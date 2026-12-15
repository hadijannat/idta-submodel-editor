import { test, expect } from '@playwright/test';
import { TemplateSelectorPage } from '../../pages/template-selector.page';

test.describe('Template search responses', () => {
  let templateSelector: TemplateSelectorPage;
  test.beforeEach(async ({ page }) => {
    templateSelector = new TemplateSelectorPage(page);
    await templateSelector.goto();
  });

  test('hides old choices and cancels an earlier search before it can replace the results', async ({
    page,
  }) => {
    let release!: () => void;
    const hold = new Promise<void>((resolve) => {
      release = resolve;
    });
    const earlier = /\/api\/templates\?[^#]*\bsearch=Nameplate(?:&|$)/;
    await page.route(earlier, async (route) => {
      const response = await route.fetch();
      await hold;
      await route.fulfill({ response });
    });
    const sent = page.waitForRequest(earlier);
    const cancelled = page.waitForEvent('requestfailed', (request) => earlier.test(request.url()));
    try {
      await templateSelector.searchInput.fill('Nameplate');
      await sent;
      await expect(templateSelector.templateList).toHaveAttribute('aria-busy', 'true');
      await expect(templateSelector.loadingIndicator).toBeVisible();
      await expect(templateSelector.templateCards).toHaveCount(0);
      await templateSelector.searchTemplates('NonExistentTemplate12345');
      await expect(templateSelector.emptyState).toBeVisible();
    } finally {
      release();
    }
    await cancelled;
    // Allow a stale rejection to reach React before checking the final list.
    await page.evaluate(
      () =>
        new Promise<void>((done) =>
          requestAnimationFrame(() => requestAnimationFrame(() => done()))
        )
    );
    await expect(templateSelector.searchInput).toHaveValue('NonExistentTemplate12345');
    await expect(templateSelector.emptyState).toBeVisible();
    await expect(templateSelector.templateCards).toHaveCount(0);
  });

  test('distinguishes a failed search from no results and retries only the list', async ({
    page,
  }) => {
    let refreshes = 0;
    await page.route('**/api/templates/refresh', (route) => {
      refreshes++;
      return route.fulfill({ json: { cleared: 0 } });
    });
    await page.route(
      '**/api/templates?*',
      (route) => route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable' } }),
      { times: 1 }
    );
    await templateSelector.searchInput.fill('Nameplate');
    await expect(page.getByRole('alert')).toContainText('Error loading templates');
    await expect(templateSelector.templateCards).toHaveCount(0);
    await expect(templateSelector.emptyState).toHaveCount(0);
    await expect(templateSelector.waitForTemplatesLoaded()).rejects.toThrow(
      'Error loading templates'
    );
    await page.getByRole('button', { name: 'Retry loading list' }).click();
    await templateSelector.waitForTemplatesLoaded();
    await expect(templateSelector.getTemplateCard('Digital Nameplate')).toBeVisible();
    expect(refreshes).toBe(0);
  });

  test('keeps only the chosen release line current when identical names appear', async ({
    page,
  }) => {
    await templateSelector.searchTemplates('Nameplate');
    const card = templateSelector.getTemplateCard('Digital Nameplate');
    await expect(card).toHaveCount(1);
    await card.press('Enter');
    await page.getByRole('button', { name: 'Back to templates' }).click();
    await templateSelector.waitForTemplatesLoaded();
    await templateSelector.filterByStatus('all');
    await expect(card).toHaveCount(2);
    const current = templateSelector.templateList.locator('.selected');
    await expect(current).toHaveCount(1);
    await expect(current).toHaveRole('button');
    await expect(current).toHaveAttribute('aria-current', 'true');
    await expect(current).not.toContainText('Deprecated');
  });

  test('keeps results and controls inside the panel on a narrow screen', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 });
    await templateSelector.filterByStatus('all');
    await expect(templateSelector.templateCards.first()).toBeVisible();
    await expect(templateSelector.statusFilter).toBeVisible();
    await expect(templateSelector.refreshButton).toBeVisible();
    const overflow = await page.locator('.template-selector').evaluate((panel) => {
      const bounds = panel.getBoundingClientRect();
      const left = Math.max(0, bounds.left);
      const right = Math.min(innerWidth, bounds.right);
      const controls = panel.querySelectorAll(
        '.template-selector-header, .template-filter, button, .search-input, .template-item-header, .template-group-heading'
      );
      return Array.from(controls)
        .filter((node) => {
          const box = node.getBoundingClientRect();
          return (
            !box.width ||
            box.left < left - 1 ||
            box.right > right + 1 ||
            node.scrollWidth > node.clientWidth + 1
          );
        })
        .map((node) => node.textContent?.trim() || node.className);
    });
    expect(overflow).toEqual([]);
  });

  test('applies the status filter to the current query', async ({ page }) => {
    await templateSelector.searchTemplates('Nameplate');
    const published = await templateSelector.getTemplateCount();
    for (const status of ['all', 'published'] as const) {
      const sent = page.waitForRequest((request) => {
        const url = new URL(request.url());
        return (
          url.pathname === '/api/templates' &&
          url.searchParams.get('search') === 'Nameplate' &&
          url.searchParams.get('status') === status
        );
      });
      await templateSelector.filterByStatus(status);
      await sent;
      await expect(templateSelector.searchInput).toHaveValue('Nameplate');
      const deprecated = templateSelector.templateList.getByText('Deprecated', { exact: true });
      if (status === 'all') {
        await expect(deprecated.first()).toBeVisible();
        expect(await templateSelector.getTemplateCount()).toBeGreaterThan(published);
      } else {
        await expect(deprecated).toHaveCount(0);
      }
    }
    await expect(templateSelector.templateCards).toHaveCount(published);
  });
});
