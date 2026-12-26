// SPDX-License-Identifier: MPL-2.0
/** The combined result must describe the same request, ZIP and buyer agreement. */
import { BuyerProblem } from './buyerRequest';
import { hash } from './integrity';
import { verifyInspection } from './receipt';
import type { Catalogue, QuantityCheck, QuantityInspection } from './types';

function reject(): never {
  throw new BuyerProblem(
    'The quantity result is incomplete or belongs to different files. Select all three originals and inspect again.',
    'Das Messergebnis ist unvollständig oder gehört zu anderen Dateien. Alle drei Originale auswählen und erneut prüfen.'
  );
}

function exactKeys(value: object, fields: string[]) {
  if (
    !value ||
    typeof value !== 'object' ||
    Array.isArray(value) ||
    Object.keys(value).length !== fields.length ||
    fields.some((field) => !Object.prototype.hasOwnProperty.call(value, field))
  )
    reject();
}

function checkFailures(check: QuantityCheck, eligible: boolean) {
  const { failures, expected, passed } = check;
  if (!Array.isArray(failures) || failures.length > expected || passed !== (failures.length === 0))
    reject();
  if (!eligible || failures[0]?.reason === 'asset-mismatch') {
    if (
      failures.length !== 1 ||
      failures[0]?.reason !== (eligible ? 'asset-mismatch' : 'inspection-or-reader-failed')
    )
      reject();
    exactKeys(failures[0], ['reason']);
    return;
  }
  let previous = -1;
  for (const failure of failures) {
    exactKeys(failure, ['index', 'reason']);
    if (
      !('index' in failure) ||
      !Number.isSafeInteger(failure.index) ||
      failure.index <= previous ||
      failure.index >= expected ||
      !['missing', 'ambiguous', 'property-type', 'value-mismatch', 'unit-mismatch'].includes(
        failure.reason
      )
    )
      reject();
    previous = failure.index;
  }
}

export async function verifyQuantityInspection(
  result: QuantityInspection,
  original: File,
  file: File,
  agreement: File,
  signal: AbortSignal,
  catalogue: Catalogue
) {
  signal.throwIfAborted();
  exactKeys(result, ['studioQuantityInspection', 'passed', 'inspection', 'quantity']);
  const { inspection, quantity } = result;
  if (result.studioQuantityInspection !== 1 || !/\.zip$/i.test(file.name)) reject();
  await verifyInspection(inspection, original, file, signal, catalogue);
  exactKeys(quantity, [
    'quantityCheck',
    'passed',
    'checkedAt',
    'expected',
    'failures',
    'requestSha256',
    'agreementSha256',
    'inputSha256',
    'productSha256',
  ]);
  if (
    quantity.quantityCheck !== 1 ||
    quantity.requestSha256 !== inspection.original.sha256 ||
    quantity.inputSha256 !== inspection.input.sha256 ||
    quantity.productSha256 !== inspection.sha256 ||
    quantity.checkedAt !== inspection.checkedAt ||
    !Number.isSafeInteger(quantity.expected) ||
    quantity.expected < 1 ||
    quantity.expected > 128 ||
    result.passed !== (inspection.passed && quantity.passed)
  )
    reject();
  const eligible =
    inspection.passed &&
    inspection.reader?.status === 'passed' &&
    inspection.requestMatch === 'matched' &&
    inspection.format.startsWith('aasx-');
  checkFailures(quantity, eligible);
  signal.throwIfAborted();
  const bytes = new Uint8Array(await agreement.arrayBuffer());
  signal.throwIfAborted();
  if ((await hash(bytes)) !== quantity.agreementSha256) reject();
  signal.throwIfAborted();
  let selected;
  try {
    selected = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
  } catch {
    reject();
  }
  if (
    selected?.quantityAgreement !== 1 ||
    selected.requestSha256 !== quantity.requestSha256 ||
    !Array.isArray(selected.quantities) ||
    selected.quantities.length !== quantity.expected
  )
    reject();
}
