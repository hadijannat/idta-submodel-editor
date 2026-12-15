import { expect, test } from '@playwright/test';
import {
  button,
  field,
  locate,
  openFields,
  openPlan,
  review,
  saved,
  start,
} from './published-helpers';

for (const [number, id, suffix, media, content] of [
  [
    '02067',
    'calendar',
    'ics',
    'text/calendar',
    [
      'BEGIN:VCALENDAR',
      'VERSION:2.0',
      'PRODID:-//Test//EN',
      'BEGIN:VEVENT',
      'UID:day@example.org',
      'DTSTAMP:20261010T100000Z',
      'DTSTART:20261011T120000Z',
      'END:VEVENT',
      'END:VCALENDAR',
      '',
    ].join('\r\n'),
  ],
  [
    '02075',
    'AutomationMLData',
    'aml',
    'model/vnd.automationml+xml',
    '<CAEXFile xmlns="http://www.dke.de/CAEX" SchemaVersion="3.0" FileName="job.aml"><InstanceHierarchy Name="Equipment"/></CAEXFile>',
  ],
] as const) {
  test('All fields applies the guide’s file and media rules for ' + number, async ({ page }) => {
    await start(page, number);
    const guided = field(page, id);
    const picker = guided.locator('input[type=file]');
    await expect(picker).toHaveAttribute('accept', '.' + suffix);
    // The calendar is optional and appears in All fields once it exists in the draft.
    if (number === '02067') {
      await guided.getByRole('button', { name: 'Use an external link' }).click();
      await guided.getByLabel('URL', { exact: true }).fill('https://example.org/plan.ics');
      await guided.getByLabel('Media type', { exact: true }).fill(media);
      await guided.getByRole('button', { name: 'Apply link' }).click();
      await expect(guided).toContainText('plan.ics');
    }
    await button(page, 'All fields').click();
    const file = page.locator('[data-key="' + id + '"]');
    const chooser = file.locator('input[type=file]');
    await expect(chooser).toHaveAttribute('accept', '.' + suffix);
    await file.getByRole('button', { name: /Use an external link|Edit link/ }).click();
    await file.getByLabel('URL', { exact: true }).fill('https://example.org/job.' + suffix);
    await file.getByLabel(/^Media type/).fill('image/png');
    await file.getByRole('button', { name: 'Apply link' }).click();
    await expect(file.getByLabel(/^Media type/)).toHaveAttribute('aria-invalid', 'true');
    await file.getByRole('button', { name: 'Cancel' }).click();
    await chooser.setInputFiles({
      name: 'job.' + suffix,
      mimeType: media,
      buffer: Buffer.from(content),
    });
    await expect(file).toContainText('job.' + suffix);
    await page.getByRole('button', { name: /^Guided fields(?: \d+)?$/ }).click();
    await expect(guided).toContainText('job.' + suffix);
    await saved(page);
    const { environment } = await review(page);
    expect(locate(environment.submodels![0].submodelElements!, id)).toMatchObject({
      value: '/aasx/files/job.' + suffix,
      contentType: media,
    });
  });
}

test('Undo and Redo discard a stale external link and restore the current address', async ({
  page,
}) => {
  const plan = await openPlan(page, '02075@1.0.2');
  const project = plan.root.children?.find((f) => f.plantFile);
  if (!project) throw new Error('Missing project');
  const first = 'https://example.org/old.aml',
    second = 'https://example.org/new.aml';
  await openFields(page, plan, [{ ...project.element, value: first }]);
  const file = field(page, 'AutomationMLData');
  const edit = file.getByRole('button', { name: 'Edit link' });
  const address = file.getByLabel('URL', { exact: true });
  await edit.click();
  await address.fill(second);
  await file.getByRole('button', { name: 'Apply link' }).click();
  await edit.click();
  await expect(address).toHaveValue(second);
  await button(page, 'Undo').click();
  await expect(address).toHaveCount(0);
  await edit.click();
  await expect(address).toHaveValue(first);
  await address.fill('https://example.org/unconfirmed.aml');
  await button(page, 'Redo').click();
  await expect(address).toHaveCount(0);
  await edit.click();
  await expect(address).toHaveValue(second);
  await file.getByRole('button', { name: 'Cancel' }).click();
  const { environment } = await review(page);
  expect(locate(environment.submodels![0].submodelElements!, 'AutomationMLData')?.value).toBe(
    second
  );
});

test('a successful external link clears the failed attachment and its accessible error', async ({
  page,
}) => {
  await start(page, '02075');
  const file = field(page, 'AutomationMLData');
  await file.getByRole('button', { name: 'Use an external link' }).click();
  const url = 'https://example.org/repaired.aml';
  await file.getByLabel('URL', { exact: true }).fill(url);
  const input = file.locator('input[type=file]');
  await input.setInputFiles({
    name: 'broken.aml',
    mimeType: 'application/xml',
    buffer: Buffer.from('<CAEXFile>'),
  });
  await expect(file.getByRole('alert')).toBeVisible();
  await expect(input).toHaveAttribute('aria-invalid', 'true');
  await file.getByRole('button', { name: 'Apply link' }).click();
  await expect(file).toContainText(url);
  await expect(file.getByRole('alert')).toHaveCount(0);
  await expect(input).not.toHaveAttribute('aria-invalid', 'true');
  await expect(file.getByRole('button', { name: 'Replace' })).not.toHaveAttribute(
    'aria-invalid',
    'true'
  );
});
