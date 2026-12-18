// SPDX-License-Identifier: MPL-2.0
import { describe, expect, it } from 'vitest';

import { adjacentStep, canOpenStep, openStepIds } from '../wizardNavigation';

const step = (id: number, toolId: string | null = null, enabled = true) => ({
  id,
  toolId,
  enabled,
});
const steps = [
  step(1),
  step(2),
  step(3, 'smart-mapper'),
  step(4, 'magic-import', false),
  step(5),
  step(6, 'export-panel'),
  step(7, 'dataspace-connector', false),
];
const ready = { template: true, schema: true };

describe('openStepIds', () => {
  it('keeps built-in steps and tool steps that can launch', () => {
    expect(openStepIds(steps)).toEqual([1, 2, 3, 5, 6]);
  });

  it('returns ascending IDs whatever order the registry reports', () => {
    expect(openStepIds([step(6, 'export-panel'), step(2), step(5), step(1)])).toEqual([1, 2, 5, 6]);
  });
});

describe('adjacentStep', () => {
  const open = openStepIds(steps);

  it('passes over a tool step that cannot launch', () => {
    expect(adjacentStep(open, 3, 'next')).toBe(5);
    expect(adjacentStep(open, 5, 'previous')).toBe(3);
  });

  it('stays on the first and last open step', () => {
    expect(adjacentStep(open, 1, 'previous')).toBe(1);
    expect(adjacentStep(open, 6, 'next')).toBe(6);
  });

  it('leads away from a step whose tool was switched off while it was on screen', () => {
    expect(adjacentStep(open, 4, 'previous')).toBe(3);
    expect(adjacentStep(open, 4, 'next')).toBe(5);
    expect(adjacentStep(open, 7, 'previous')).toBe(6);
  });

  it('has nowhere to skip to from a closed last step', () => {
    expect(adjacentStep(open, 7, 'next')).toBe(7);
  });
});

describe('canOpenStep', () => {
  const open = openStepIds(steps);

  it('always allows template selection', () => {
    expect(canOpenStep(1, open, { template: false, schema: false })).toBe(true);
  });

  it('needs a template for configuration and a loaded schema for later steps', () => {
    expect(canOpenStep(2, open, { template: false, schema: false })).toBe(false);
    expect(canOpenStep(2, open, { template: true, schema: false })).toBe(true);
    expect(canOpenStep(3, open, { template: true, schema: false })).toBe(false);
    expect(canOpenStep(3, open, ready)).toBe(true);
    expect(canOpenStep(5, open, { template: true, schema: false })).toBe(false);
    expect(canOpenStep(5, open, ready)).toBe(true);
  });

  it('refuses a tool step that cannot launch and a step that does not exist', () => {
    expect(canOpenStep(4, open, ready)).toBe(false);
    expect(canOpenStep(7, open, ready)).toBe(false);
    expect(canOpenStep(9, open, ready)).toBe(false);
    expect(canOpenStep(0, open, ready)).toBe(false);
  });
});
