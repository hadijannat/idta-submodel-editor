// SPDX-License-Identifier: MPL-2.0
/** Buyer-held expectations. No delivery, supplier values or persistent storage. */
import { buyerContract, requestBytes } from './buyerContract';
import { BuyerProblem, sameRequest } from './buyerRequest';
import { hash } from './integrity';
import type { Buyer, BuyerRequest } from './types';

export type ExpectedValue = {
  submodelId: string;
  semanticId: string;
  value: string;
  unitId: string;
};

export type AgreementSource = { buyer: BuyerRequest; requestSha256: string };
export const maximumValues = 128;

export function emptyValue(submodelId = ''): ExpectedValue {
  return { submodelId, semanticId: '', value: '', unitId: '' };
}

export async function bindRequest(
  bytes: Uint8Array<ArrayBuffer>,
  issued: Buyer
): Promise<AgreementSource> {
  if (
    !bytes.byteLength ||
    bytes.byteLength > buyerContract.requestBytes ||
    issued.schemaVersion !== 2 ||
    !['aasx-json', 'aasx-xml'].includes(issued.format)
  ) {
    throw new BuyerProblem(
      'Choose an original v2 request for an AASX delivery.',
      'Eine v2-Originalanfrage für eine AASX-Lieferung wählen.'
    );
  }
  let same = false;
  try {
    const original = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
    same = sameRequest(original, issued);
  } catch {
    // An ambiguous or unreadable request must not be used to bind measurements.
  }
  if (!same)
    throw new BuyerProblem(
      'The checked request differs from the original file.',
      'Die geprüfte Anfrage weicht von der Originaldatei ab.'
    );
  return { buyer: issued, requestSha256: await hash(bytes) };
}

type Location = 'asset' | 'rows' | 'size' | keyof ExpectedValue;
type Problem = { at: Location; index?: number; duplicate?: number };
export type Prepared = { data: string; bytes: number } | { problem: Problem };

const identifier = (value: string) =>
  value.length > 0 && Array.from(value).length <= 2048 && !/[\s\p{Cc}\p{Cs}]/u.test(value);

export function prepareValues(
  requestSha256: string,
  globalAssetId: string,
  rows: ExpectedValue[]
): Prepared {
  if (!/^[0-9a-f]{64}$/.test(requestSha256))
    throw new BuyerProblem('Check the request again.', 'Anfrage erneut prüfen.');
  if (!identifier(globalAssetId)) return { problem: { at: 'asset' } };
  if (!rows.length || rows.length > maximumValues) return { problem: { at: 'rows' } };
  const seen = new Map<string, number>();
  const quantities: ExpectedValue[] = [];
  for (const [index, row] of rows.entries()) {
    const { submodelId, semanticId, value, unitId } = row;
    if (!identifier(submodelId)) return { problem: { at: 'submodelId', index } };
    if (!identifier(semanticId)) return { problem: { at: 'semanticId', index } };
    const pair = JSON.stringify([submodelId, semanticId]);
    const duplicate = seen.get(pair);
    if (duplicate !== undefined) return { problem: { at: 'semanticId', index, duplicate } };
    seen.set(pair, index);
    if (
      value.length > 128 ||
      !/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$/.test(value) ||
      /\s/.test(value)
    )
      return { problem: { at: 'value', index } };
    if (!identifier(unitId)) return { problem: { at: 'unitId', index } };
    quantities.push({ submodelId, semanticId, value, unitId });
  }
  const data = JSON.stringify({ quantityAgreement: 1, requestSha256, globalAssetId, quantities });
  const bytes = requestBytes(data);
  if (bytes > buyerContract.requestBytes) return { problem: { at: 'size' } };
  return { data, bytes };
}
