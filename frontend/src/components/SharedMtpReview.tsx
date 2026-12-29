// SPDX-License-Identifier: MPL-2.0
import type { ElementFormData } from '../types/aas-elements';
import type { SubmodelUISchema } from '../types/ui-schema';

type Decision = { templateSha256: string; companionId: string; href: string };
type Props = {
  proposal?: SubmodelUISchema['sharedMtpFile'];
  templateSha256?: string | null;
  current?: ElementFormData;
  stored?: unknown;
  onChange: (value: Decision | undefined) => void;
};

// Keep this narrow offer aligned with the server. Never resolve a supplied link.
function eligible(value: unknown): value is string {
  if (typeof value !== 'string' || value.length > 1024 || /\s/.test(value)) return false;
  const [authority, ...parts] = value.slice('https://'.length).split('/');
  if (!value.startsWith('https://') || parts.length === 0) return false;
  return /^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$/.test(authority)
    && parts.every((segment) => /^[A-Za-z0-9_~-][A-Za-z0-9._~-]*$/.test(segment))
    && /^.+\.mtp$/i.test(parts[parts.length - 1]);
}

export function SharedMtpReview({ proposal, templateSha256, current, stored, onChange }: Props) {
  if (!proposal && stored == null) return null;
  const href = current?.value;
  const candidate = proposal && templateSha256 && eligible(href)
    && (current?.contentType === undefined || current.contentType === 'application/mtp')
    && (current?.semanticId === undefined
      || current.semanticId === 'https://admin-shell.io/vdi/2658/1/0/MTPSUCLib/ModuleTypePackage')
    && !current?.occurrences?.length
    ? { templateSha256, companionId: proposal.companionId, href } : null;
  const accepted = candidate && stored && typeof stored === 'object'
    && 'templateSha256' in stored && stored.templateSha256 === candidate.templateSha256
    && 'href' in stored && stored.href === candidate.href
    && 'companionId' in stored && stored.companionId === candidate.companionId
    && Object.keys(stored).length === 3;

  return (
    <section className="classic-package-files" aria-labelledby="shared-mtp-title">
      <h3 id="shared-mtp-title">Shared MTP file</h3>
      {proposal && (
        <p>Two submodels refer to <code>{proposal.path}</code>. The other reference belongs to
          ProcessEquipmentAssembly <code>{proposal.companionId}</code>.</p>
      )}
      {stored != null ? (
        <>
          {accepted && candidate ? (
            <p role="status">Both references will use the reviewed link <code>{candidate.href}</code>.</p>
          ) : <p role="alert">The source or file edit has changed. Clear the old decision and review again.</p>}
          <button type="button" className="btn btn-secondary" onClick={() => onChange(undefined)}>
            Clear shared link
          </button>
        </>
      ) : candidate ? (
        <>
          <p>Only proceed if the assembly should use the same approved file.
            The link is included in the exported model. Its contents are neither fetched nor packaged.</p>
          <p><code>{candidate.href}</code></p>
          <button type="button" className="btn btn-secondary" onClick={() => onChange(candidate)}>
            Use this link in both submodels
          </button>
        </>
      ) : (
        <p>For a linked delivery, enter a plain HTTPS address ending in .mtp in MTPFile and
          keep the type application/mtp. For a self-contained package, obtain the corrected source.</p>
      )}
    </section>
  );
}
