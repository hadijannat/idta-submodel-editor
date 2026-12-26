// SPDX-License-Identifier: MPL-2.0
/** Check the open application dialog at desktop and narrow widths. */
export async function checkDialog(page, label, screens) {
  const prior = page.viewportSize();
  for (const [width, height] of [
    [1440, 900],
    [320, 225],
  ]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => document.fonts.ready);
    const result = await page.evaluate(async () => {
      const current = document.querySelector('dialog[open]');
      const layout = Math.max(
        document.documentElement.scrollWidth - innerWidth,
        current.scrollWidth - current.clientWidth
      );
      const audit = await window.axe.run(document, {
        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] },
        resultTypes: ['violations'],
      });
      return { overflow: layout, violations: audit.violations.map((v) => v.id) };
    });
    if (result.overflow > 1 || result.violations.length)
      return {
        error:
          label + '-' + width + '-overflow-' + result.overflow + '-' + result.violations.join('-'),
      };
    screens.push({ label, width, height, ...result });
  }
  await page.setViewportSize(prior);
}
