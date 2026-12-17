import { guess, toDrafts } from './catalogue';
import { exampleFile } from './http';
import { exampleParts, readSheet } from './importFiles';
import { examples, lookup, nameplate, setText, shellOf } from './model';
import type { Catalogue } from './types';

export async function makeExamples(catalogue: Catalogue) {
  const [[csv, sheet], parts] = await Promise.all([
    exampleFile('example-catalogue.csv').then(
      async (file) => [file, await readSheet(file)] as const
    ),
    exampleParts(),
  ]);
  const drafts = toDrafts(catalogue, sheet, guess(sheet.columns), parts, csv.name, examples[0]);
  for (const d of drafts) {
    d.example = true;
    d.label = 'Pump ' + d.label;
    shellOf(d)!.idShort = d.label.replace(/[^A-Za-z0-9]/g, '');
  }
  const first = drafts[0];
  setText(lookup(nameplate(first), 'PostalCode')!, '');
  first.citations = first.citations.filter((c) => c.key !== 'PostalCode.en');
  return drafts;
}
