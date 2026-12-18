// SPDX-License-Identifier: MPL-2.0
/**
 * Which wizard steps a user can open, and which step Back, Skip and Continue lead to.
 */

interface Step {
  id: number;
  toolId: string | null;
  enabled: boolean;
}

/** What the editor has loaded so far. */
export interface WizardProgress {
  /** A template is selected. */
  template: boolean;
  /** Its schema is loaded without an error. */
  schema: boolean;
}

/** IDs of the built-in steps and of every tool step that can launch, in ascending order. */
export function openStepIds(steps: readonly Step[]): number[] {
  return steps
    .filter((step) => step.toolId === null || step.enabled)
    .map((step) => step.id)
    .sort((a, b) => a - b);
}

/**
 * The nearest open step before or after `current`, or `current` when there is none.
 *
 * `current` need not be open. A tool can be switched off while its step is on screen,
 * and Back and Skip must still lead away from it.
 */
export function adjacentStep(
  open: readonly number[],
  current: number,
  direction: 'next' | 'previous'
): number {
  if (direction === 'next') return open.find((id) => id > current) ?? current;
  return open.filter((id) => id < current).pop() ?? current;
}

/** Whether a user may move to `step` now. */
export function canOpenStep(
  step: number,
  open: readonly number[],
  progress: WizardProgress
): boolean {
  if (step === 1) return true;
  if (step === 2) return progress.template;
  return step >= 3 && progress.schema && open.includes(step);
}
