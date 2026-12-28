import type { ConceptChoice } from '../types/ui-schema';

export function reviewedDefinitions(choices: ConceptChoice[] = [], selected: unknown): boolean {
  if (selected == null) return choices.length === 0;
  if (typeof selected !== 'object' || Array.isArray(selected)) return false;
  const values = selected as Record<string, unknown>;
  return Object.keys(values).length === choices.length && choices.every((choice) =>
    choice.options.some(({ sha256 }) => sha256 === values[choice.key])
  );
}
