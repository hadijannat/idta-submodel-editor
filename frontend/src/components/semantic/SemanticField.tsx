import { useState } from 'react';
import { useFormContext, useWatch } from 'react-hook-form';
import SemanticChip from './SemanticChip';
import SemanticLookupModal from './SemanticLookupModal';

interface SemanticFieldProps {
  /** Form path of the identifier. */
  name: string;
  caption?: string;
  /** The identifier in the template or the opened file. It stays the reference. */
  given?: string | null;
  elementType?: string | null;
  valueType?: string | null;
}

/** The semantic identifier of one element, with its lookup. */
export default function SemanticField({
  name,
  caption = 'Semantic',
  given,
  elementType,
  valueType,
}: SemanticFieldProps) {
  const { control, setValue } = useFormContext();
  const [open, setOpen] = useState(false);
  const entered = useWatch({ control, name }) as string | null | undefined;
  // An export keeps the given identifier unless the form says otherwise.
  const value = entered === undefined ? given : entered;
  const set = (next: string | null) => setValue(name, next, { shouldDirty: true });
  return (
    <div className="semantic-row">
      <span className="aas-sublabel">{caption}</span>
      <SemanticChip
        semanticId={value}
        given={given}
        onOpen={() => setOpen(true)}
        onClear={() => set(given ?? null)}
      />
      {open && (
        <SemanticLookupModal
          onClose={() => setOpen(false)}
          onApply={set}
          currentSemanticId={value}
          givenSemanticId={given}
          elementType={elementType}
          valueType={valueType}
        />
      )}
    </div>
  );
}
