// SPDX-License-Identifier: MPL-2.0
import type { VersionList } from '../../hooks/useTemplateSelection';

interface Props {
  versions?: VersionList;
  selected: string | null;
  latest?: string | null;
  onChange: (version: string | null) => void;
  onRetry: () => void;
}

export default function VersionPicker({ versions, selected, latest, onChange, onRetry }: Props) {
  if (!versions) return null;
  if (versions.status === 'loading') {
    return <p role="status">Loading available versions…</p>;
  }
  if (versions.status === 'unavailable') {
    return (
      <div className="form-field">
        <p role="status">The version list is unavailable. You can keep editing this release.</p>
        <button type="button" className="btn btn-secondary" onClick={onRetry}>
          Retry version list
        </button>
      </div>
    );
  }
  if (!versions.items.length && !selected) return null;
  const missing = selected && !versions.items.some((item) => item.version === selected);
  return (
    <div className="form-field">
      <label htmlFor="template-version">Template version</label>
      <select
        id="template-version"
        value={selected ?? ''}
        onChange={(e) => onChange(e.target.value || null)}
      >
        <option value="">Latest{latest ? ' (' + latest + ')' : ''}</option>
        {missing && <option value={selected}>{selected} — in use</option>}
        {versions.items.map((item) => (
          <option key={item.version} value={item.version}>
            {item.version}
            {item.latest ? ' — latest' : ''}
            {item.sample_only ? ' — sample only' : ''}
          </option>
        ))}
      </select>
    </div>
  );
}
