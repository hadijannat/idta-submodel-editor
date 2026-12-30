// SPDX-License-Identifier: MPL-2.0
import { useWatch } from 'react-hook-form';
import type { ElementFormData } from '../../types/aas-elements';
import type { UIElementSchema } from '../../types/ui-schema';
import { alternativeGroups, selection } from '../../utils/alternatives';
import { elementLabel } from '../../utils/fieldRequirements';
import './AlternativeSummary.css';

interface Props {
  siblings?: UIElementSchema[];
  path: string;
}

function Group({ path, members }: { path: string; members: UIElementSchema[] }) {
  const values = useWatch({ name: path }) as Record<string, ElementFormData> | undefined;
  const { active, valid } = selection(members, values);
  const conflict = active.length > 0 && !valid;
  const message = conflict
    ? 'Conflicting entries. Clear the other alternatives and any repeated entries.'
    : valid
      ? 'One alternative in use. Complete its required fields.'
      : 'Choose exactly one alternative. Fill in one section and leave the others empty.';

  return (
    <div className="aas-alternatives" data-conflict={conflict} role="status" aria-atomic="true">
      <strong>{message}</strong>
      <ul>
        {members.map(member => (
          <li key={member.idShort} data-active={active.includes(member)}>
            {active.includes(member) && <span>In use · </span>}
            {elementLabel(member)}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Watch only containers with real alternatives. Never change a stored field. */
export function AlternativeSummary({ siblings = [], path }: Props) {
  return [...alternativeGroups(siblings)].map(([key, members]) => (
    <Group key={key} members={members} path={path} />
  ));
}
