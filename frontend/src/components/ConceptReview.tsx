import { useMemo } from 'react';
import { useFormContext, useWatch } from 'react-hook-form';
import type { ConceptChoice, UIElementSchema } from '../types/ui-schema';
import { conceptReferences } from '../utils/conceptReferences';
import type { SubmodelFormData } from '../types/aas-elements';
import { conceptReceipt } from '../utils/reviewedDefinitions';

function varyingFields(choice: ConceptChoice): string[] {
  const keys = new Set(choice.options.flatMap(({ definition }) => Object.keys(definition)));
  return [...keys].filter((key) =>
    new Set(choice.options.map(({ definition }) => JSON.stringify(definition[key]))).size > 1
  );
}

/** Show every option from the package. Only the two SHA-256 identifiers travel in the form. */
export function ConceptReview({ choices, elements, templateSha256 }: {
  choices: ConceptChoice[];
  elements?: UIElementSchema[];
  templateSha256?: string | null;
}) {
  const { control, setValue } = useFormContext<SubmodelFormData>();
  const stored = useWatch({ control, name: 'metadata.conceptSelections' });
  const selected = stored && typeof stored === 'object' && !Array.isArray(stored)
    ? stored as Record<string, unknown> : {};
  const references = useMemo(() => conceptReferences(choices, elements ?? []), [choices, elements]);
  const receipt = conceptReceipt(choices, templateSha256, selected);

  function saveReceipt() {
    if (!receipt) return;
    const link = document.createElement('a');
    const file = new Blob([JSON.stringify(receipt, null, 2) + '\n'], { type: 'application/json' });
    link.href = URL.createObjectURL(file);
    link.download = 'concept-receipt-' + receipt.templateSha256.slice(0, 12) + '.json';
    document.body.appendChild(link);
    try {
      link.click();
    } finally {
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    }
  }
  return (
    <section className="concept-review" aria-labelledby="concept-review-title">
      <h3 id="concept-review-title">Choose the concept definitions to deliver</h3>
      {choices.length === 0 ? (
        <p>Stored choices belong to a different source package. Clear them to continue.</p>
      ) : <p>
        These IDs have more than one definition in the source package. Compare the
        differences and select the definition agreed with the buyer for each ID.
        The same definition applies wherever that ID appears. The paths below show
        references in the original form. Check the package for other submodels or
        references. If the fields need different meanings, keep the draft and ask
        the template owner for separate IDs.
      </p>}
      {choices.map((choice) => {
        const differences = varyingFields(choice);
        const uses = references.get(choice.id) ?? [];
        return (
          <fieldset key={choice.key}>
            <legend>{choice.id}</legend>
            {uses.length ? (
              <div className="concept-references">
                <strong>Where this ID appears in the form</strong>
                <ul>
                  {uses.map(({ path, role }, index) => (
                    <li key={index}><code>{path}</code><span>{role}</span></li>
                  ))}
                </ul>
              </div>
            ) : (
              <p>No exact match in the form. Check the original package for other uses.</p>
            )}
            {choice.valueListUses?.length ? (
              <div className="concept-references">
                <strong>Value lists in the source package</strong>
                <p>
                  Check each listed entry, counting from 1. The form can show a
                  repeated option only once.
                </p>
                <ul>
                  {choice.valueListUses.map((use, index) => (
                    <li key={index}>
                      <code>{use.conceptId}</code>
                      <span>
                        Specification {use.specification} ·{' '}
                        {use.positions.length === 1 ? 'Entry' : 'Entries'} {use.positions.join(', ')}
                      </span>
                      <details>
                        <summary>Source definition SHA-256</summary>
                        <code>{use.definitionSha256}</code>
                      </details>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            <div className="concept-options">
              {choice.options.map(({ sha256, definition }, index) => (
                <div key={sha256}>
                  <label>
                    <input type="radio" value={sha256} required
                      name={`concept-${choice.key}`}
                      checked={selected[choice.key] === sha256}
                      onChange={() => setValue(
                        'metadata.conceptSelections',
                        { ...selected, [choice.key]: sha256 },
                        { shouldDirty: true }
                      )} />
                    <strong>Definition {index + 1}</strong>
                    <code>{sha256.slice(0, 12)}</code>
                  </label>
                  {differences.map((name) => (
                    <div key={name}>
                      <strong>{name}</strong>
                      <pre>{JSON.stringify(definition[name], null, 2) ?? 'Absent'}</pre>
                    </div>
                  ))}
                  <details>
                    <summary>Full definition and SHA-256</summary>
                    <code>{sha256}</code>
                    <pre>{JSON.stringify(definition, null, 2)}</pre>
                  </details>
                </div>
              ))}
            </div>
          </fieldset>
        );
      })}
      {choices.length > 0 && (
        <div>
          <p>Save the selected hashes with the original template for offline comparison.
            Save a new receipt if you change any choice. This local file does not record buyer approval.</p>
          <button type="button" className="btn btn-secondary" disabled={!receipt}
            onClick={saveReceipt}>Save concept receipt</button>
        </div>
      )}
      <button type="button" className="btn btn-secondary" onClick={() =>
        setValue('metadata.conceptSelections', {}, { shouldDirty: true })
      }>Clear concept choices</button>
    </section>
  );
}
