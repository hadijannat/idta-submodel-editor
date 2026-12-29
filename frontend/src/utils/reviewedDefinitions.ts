import type { ConceptChoice } from '../types/ui-schema';

export function reviewedDefinitions(choices: ConceptChoice[] = [], selected: unknown): boolean {
  if (selected == null) return choices.length === 0;
  if (typeof selected !== 'object' || Array.isArray(selected)) return false;
  const values = selected as Record<string, unknown>;
  return Object.keys(values).length === choices.length && choices.every((choice) =>
    choice.options.some(({ sha256 }) => sha256 === values[choice.key])
  );
}

const digest = /^[0-9a-f]{64}$/;

/** Export only the reviewed digests. Never copy a form, identifier or definition. */
export function conceptReceipt(
  choices: ConceptChoice[],
  templateSha256: string | null | undefined,
  selected: Record<string, unknown>
) {
  if (!choices.length || !templateSha256 || !digest.test(templateSha256)
    || !reviewedDefinitions(choices, selected)) return null;
  const selections: Record<string, string> = {};
  for (const { key } of choices) {
    const option = selected[key];
    if (!digest.test(key) || typeof option !== 'string' || !digest.test(option)
      || key in selections) return null;
    selections[key] = option;
  }
  return { schema: 'classic-concept-receipt/v1', templateSha256, selections };
}
