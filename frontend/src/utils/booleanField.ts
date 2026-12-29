// SPDX-License-Identifier: MPL-2.0
/** Match supported boolean values without changing a missing answer into false. */
export function booleanAnswer(input: unknown): unknown {
  if (input === true || input === 1 || input === '1' || input === 'true') return true;
  if (input === false || input === 0 || input === '0' || input === 'false') return false;
  return input;
}

export function booleanChoice(input: unknown): string {
  const value = booleanAnswer(input);
  if (value == null || value === '') return '';
  return typeof value === 'boolean' ? String(value) : 'unrecognized';
}
