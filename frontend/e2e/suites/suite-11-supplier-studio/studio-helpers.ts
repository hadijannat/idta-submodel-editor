import { readFile } from 'node:fs/promises';
import { buffer } from 'node:stream/consumers';
import { expect, type Page } from '@playwright/test';
import type {
  BuyerRequest,
  Element,
  Environment,
  FilePart,
  Plan,
  Report,
} from '../../../src/studio/types';

export const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
export const field = (page: Page, id: string) => page.locator('[data-field="' + id + '"]');
export const dialog = (page: Page) => page.getByRole('dialog');
export const saved = (page: Page) =>
  expect(page.getByText('Saved on this device', { exact: true })).toBeVisible();

export const reviewTrigger = (page: Page) =>
  page.getByRole('banner').getByRole('button', { name: /^Review(?: package)?$/ });

export async function chooseCatalogueEntry(page: Page, code: string) {
  await dialog(page)
    .getByRole('button', { name: new RegExp('^IDTA ' + code + ' ·') })
    .click();
}

export async function download(page: Page, name: string) {
  const [file] = await Promise.all([page.waitForEvent('download'), button(page, name).click()]);
  // The browser and the test runner may use different filesystems.
  return buffer(await file.createReadStream());
}

export async function openPlan(page: Page, code: string): Promise<Plan> {
  const response = page.waitForResponse(
    (r) => r.url().includes('/api/studio/templates?guides=') && r.request().method() === 'GET'
  );
  await page.goto('/studio');
  const api = await response;
  const meta = (await api.json())[code];
  const source = await page.request.get(new URL('/api/studio/guides/' + meta.key, api.url()).href);
  expect(source.ok()).toBe(true);
  return source.json();
}

export async function openFields(page: Page, plan: Plan, rows: Element[]) {
  const sm = { ...plan.root.element, id: 'urn:example:sub', submodelElements: rows };
  await button(page, 'Open file').click();
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles({
      name: 'equipment.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify({ submodels: [sm] })),
    });
  await button(page, 'Open as new draft').click();
}

export async function select(page: Page, number: string, version?: string) {
  const panel = dialog(page);
  await panel.getByRole('searchbox').fill(number);
  const choice = panel
    .locator('.choice')
    .filter({ hasText: 'IDTA ' + number + ' · v' + (version ?? '') });
  await choice.click();
  await expect(choice).toHaveAttribute('aria-pressed', 'true');
}
export async function start(page: Page, number: string, version?: string) {
  await page.goto('/studio');
  await button(page, 'New product').click();
  await dialog(page).getByLabel('Product label').fill('Synthetic product');
  await select(page, number, version);
  await button(page, 'Create product').click();
  await expect(page.locator('.guideStart')).toBeVisible();
}
export async function find(page: Page, name: string) {
  await page.getByLabel('Find a field').fill(name);
  await page.locator('.guideBody .guideJump').first().click();
  return field(page, name);
}
// Capture the model the browser actually sent, before any later edit.
export async function review(page: Page) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) => r.url().endsWith('/api/studio/review') && r.request().method() === 'POST'
    ),
    reviewTrigger(page).click(),
  ]);
  expect(response.ok()).toBe(true);
  const { environment, files }: { environment: Environment; files: FilePart[] } = response
    .request()
    .postDataJSON();
  return {
    api: response.url(),
    environment,
    files,
    report: (await response.json()) as Report,
  };
}
export function elements(environment: Environment): Element[] {
  const rows = environment.submodels?.[0]?.submodelElements;
  if (!rows) throw new Error('Review did not include submodel elements');
  return rows;
}

export function members(row: Element | undefined): Element[] {
  const values = row?.value;
  if (!Array.isArray(values) || !values.every((value): value is Element => 'modelType' in value)) {
    throw new Error('Expected a group of submodel elements');
  }
  return values;
}

export function locate(rows: Element[], name: string): Element | undefined {
  for (const row of rows) {
    if (row.idShort === name) return row;
    if (row.statements) {
      const match = locate(row.statements, name);
      if (match) return match;
    }
    if (Array.isArray(row.value)) {
      const match = locate(
        row.value.filter((child): child is Element => 'modelType' in child),
        name
      );
      if (match) return match;
    }
  }
}

export async function pumpRequest(): Promise<BuyerRequest> {
  return JSON.parse(
    await readFile(
      new URL('../../../../docs/features/pump-v2.request.json', import.meta.url),
      'utf8'
    )
  );
}
export async function loadRequest(page: Page, request: BuyerRequest) {
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles({
      name: 'buyer.request.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(request)),
    });
  await expect(dialog(page).getByRole('heading', { name: request.name })).toBeVisible();
}
