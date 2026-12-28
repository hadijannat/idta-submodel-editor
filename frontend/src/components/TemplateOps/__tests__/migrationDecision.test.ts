// SPDX-License-Identifier: MPL-2.0
import { describe, expect, it } from 'vitest';
import type { FormDataMigrationResult } from '../../../services/templateOpsApi';
import { heldPreview, makeDecision, validReference, verifyDecision } from '../migrationDecision';

const scope = {
  template: 'Guide',
  sourceVersion: '1.0',
  sourceStatus: 'deprecated',
  targetVersion: '2.0',
  targetStatus: 'published',
};
const groups = [
  { reason: 'changed unit', paths: ['Pressure'], warning_indexes: [0] },
  { reason: 'Release and package checks', paths: [], warning_indexes: [1] },
];
const review = { sha256: 'c'.repeat(64), selected_file_sha256s: ['d'.repeat(64)], groups };
const result: FormDataMigrationResult = {
  source_sha256: 'a'.repeat(64),
  target_sha256: 'b'.repeat(64),
  target_version: '2.0',
  migrated_form_data: null,
  target_verified: false,
  can_apply: false,
  migration_coverage: 0,
  review,
  value_migrations: [
    {
      original_path: 'Pressure',
      migrated_path: null,
      match_reason: 'unmapped',
      confidence: 0,
      original_value: 'confidential product number',
      migrated_value: null,
    },
  ],
  warnings: ['Pressure changed unit.', 'Target export failed.'],
};
const preview = heldPreview(scope, result)!;
const choices = ['retain', 'refer'];
const time = '2026-01-15T12:23:15.000Z';

describe('held migration records', () => {
  it('only considers individual, fully identified held previews', () => {
    expect(preview.previewSha256).toBe(review.sha256);
    for (const override of [
      { can_apply: true },
      { can_apply: undefined },
      { migrated_form_data: {} },
      { source_sha256: '' },
      { target_sha256: 'x'.repeat(64) },
      { target_version: '3.0' },
      { review: null },
      { warnings: [] },
      { review: { ...review, selected_file_sha256s: ['file'] } },
    ])
      expect(heldPreview(scope, { ...result, ...override })).toBeNull();
    expect(heldPreview({ ...scope, sourceVersion: '' }, result)).toBeNull();
  });

  it('does not drop an unmapped path or reuse a warning', () => {
    for (const invalid of [
      [],
      [groups[0]],
      [groups[1]],
      [{ ...groups[0], paths: [] }, groups[1]],
      [{ ...groups[0], paths: ['Other'] }, groups[1]],
      [groups[0], { ...groups[1], warning_indexes: [0, 1] }],
      [groups[0], { ...groups[1], warning_indexes: [1, 2] }],
      [groups[0], { ...groups[1], warning_indexes: [-1, 1] }],
    ])
      expect(heldPreview(scope, { ...result, review: { ...review, groups: invalid } })).toBeNull();
  });

  it('assigns a choice to every group and excludes raw values', async () => {
    const bytes = await makeDecision(preview, 'A-22', choices, time);
    expect(bytes).not.toContain('confidential');
    expect(bytes).not.toContain('Target export failed');
    expect(JSON.parse(bytes)).toMatchObject({
      applied: false,
      state: 'held',
      decisions: [
        { group: 0, action: 'retain' },
        { group: 1, action: 'refer' },
      ],
    });
    expect(await verifyDecision(preview, bytes)).toEqual({
      reference: 'A-22',
      choices,
      recordedAt: time,
    });
  });

  it('refuses partial, unrecognized or automatic decisions', async () => {
    for (const actions of [
      ['retain'],
      ['retain', ''],
      ['apply', 'reenter'],
      ['constructor', 'retain'],
      ['__proto__', 'reenter'],
      new Array<string>(2),
      [...choices, 'refer'],
    ])
      await expect(makeDecision(preview, 'REQ-17', actions, time)).rejects.toThrow();
    for (const ref of ['', 'ab', 'Name here', 'n+a', '\nABC', '名字', 'x'.repeat(65), null]) {
      expect(validReference(ref)).toBe(false);
    }
    await expect(makeDecision(preview, 'bad name', choices, time)).rejects.toThrow();
  });

  it('rejects edited, duplicate or unrecognized fields, changed releases, files or warnings', async () => {
    const bytes = await makeDecision(preview, 'QA-003', choices, time);
    // Keep repeated keys in the serialized text so JSON parsing cannot hide them.
    expect(bytes[0]).toBe('{');
    const fields = bytes.slice(1);
    for (const changed of [
      'invalid',
      '{}',
      bytes.replace('QA-003', 'QA-004'),
      bytes.replace('retain', 'reenter'),
      bytes.replace('false', 'true'),
      '{"applied":true,' + fields,
      '{"unknown":7,' + fields,
      bytes.replace('changed unit', 'new unit'),
      bytes.replace('2026', '2025'),
      bytes.replace('Pressure', 'Force'),
    ])
      await expect(verifyDecision(preview, changed)).rejects.toThrow(/damaged/);
    for (const changed of [
      { sourceVersion: '1.0.1' },
      { targetStatus: 'deprecated' },
      { template: 'MTP' },
      { previewSha256: '7'.repeat(64) },
      { selectedFileSha256s: [] },
      { groups: preview.groups.slice().reverse() },
    ])
      await expect(verifyDecision({ ...preview, ...changed }, bytes)).rejects.toThrow(
        /different preview/
      );
  });
});
