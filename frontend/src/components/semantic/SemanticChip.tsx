import React from 'react';

interface SemanticChipProps {
  semanticId?: string | null;
  /** What the template or the opened file says. It can be restored, not cleared. */
  given?: string | null;
  onOpen: () => void;
  onClear?: () => void;
}

const truncate = (value: string, max = 28) => {
  if (value.length <= max) return value;
  return `${value.slice(0, max)}…`;
};

export const SemanticChip: React.FC<SemanticChipProps> = ({
  semanticId,
  given,
  onOpen,
  onClear,
}) => {
  const changed = !!given && semanticId !== given;
  return (
    <div className="semantic-chip-row">
      {semanticId ? (
        <span className="semantic-chip" title={semanticId}>
          {truncate(semanticId)}
        </span>
      ) : (
        <span className="semantic-chip semantic-chip-empty">No semantic ID</span>
      )}
      {changed && (
        <span className="semantic-changed" title={given}>
          Differs from the template or file
        </span>
      )}
      <div className="semantic-chip-actions">
        <button type="button" className="semantic-btn" onClick={onOpen}>
          {semanticId ? 'Look up' : 'Add'}
        </button>
        {onClear && (changed || (semanticId && !given)) && (
          <button type="button" className="semantic-btn semantic-btn-ghost" onClick={onClear}>
            {changed ? 'Restore' : 'Clear'}
          </button>
        )}
      </div>
    </div>
  );
};

export default SemanticChip;
