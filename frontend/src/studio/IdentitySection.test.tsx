// SPDX-License-Identifier: MPL-2.0
import { useState } from 'react';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { IdentitySection } from './IdentitySection';
import { Language } from './locale';
import { makeShell, subRef } from './model';
import type { Draft, Locale } from './types';
import { draft, quickStarts as catalogue } from '../../tests/studioFixtures';

afterEach(cleanup);

let saved: Draft;
let actions: string[];

function product(shell = true): Draft {
  const submodels = [
    { modelType: 'Submodel', id: 'urn:test:nameplate', idShort: 'Nameplate' },
    { modelType: 'Submodel', id: 'urn:test:data', idShort: 'TechnicalData' },
  ];
  return {
    ...draft('pump'),
    environment: {
      submodels,
      ...(shell ? { assetAdministrationShells: [makeShell(submodels)] } : {}),
    },
  };
}

function open(
  start: Draft,
  problems = new Map<string, { message: string }>(),
  locale: Locale = 'en'
) {
  saved = start;
  actions = [];
  function Page() {
    const [current, setCurrent] = useState(start);
    return (
      <Language.Provider value={locale}>
        <IdentitySection
          draft={current}
          catalogue={catalogue}
          problems={problems}
          mutate={(change, action) => {
            saved = structuredClone(current);
            change(saved);
            actions.push(action);
            setCurrent(saved);
            return true;
          }}
        />
      </Language.Provider>
    );
  }
  return render(<Page />);
}
const shell = () => saved.environment.assetAdministrationShells![0];
const links = () => shell().submodels!.map((link) => link.keys[0].value);

describe('IdentitySection', () => {
  it('shows the label, the kind of asset and one ID field for the shell, the asset and each submodel', () => {
    const start = product();
    open(start);
    expect(screen.getByLabelText('Draft label')).toHaveValue('pump');
    expect(screen.getByLabelText('Draft label')).toHaveAttribute('maxlength', '100');
    expect(screen.getByLabelText('Kind of asset')).toHaveValue('Instance');
    expect(screen.getByLabelText('Shell ID')).toHaveValue(shell().id);
    expect(screen.getByLabelText('Global asset ID')).toHaveValue(
      shell().assetInformation.globalAssetId
    );
    expect(screen.getByLabelText('Nameplate ID')).toHaveValue('urn:test:nameplate');
    expect(screen.getByLabelText('TechnicalData ID')).toHaveValue('urn:test:data');
    expect(document.getElementById('studio-submodels[1].id')).toBe(
      screen.getByLabelText('TechnicalData ID')
    );
  });

  it('renames the draft', () => {
    open(product());
    fireEvent.change(screen.getByLabelText('Draft label'), { target: { value: 'Pump 2' } });
    expect(saved.label).toBe('Pump 2');
    expect(actions).toEqual(['Renamed draft']);
  });

  it('keeps the shell link when a submodel ID is edited', () => {
    open(product());
    fireEvent.change(screen.getByLabelText('TechnicalData ID'), {
      target: { value: 'urn:test:data:2' },
    });
    expect(saved.environment.submodels![1].id).toBe('urn:test:data:2');
    expect(links()).toEqual(['urn:test:nameplate', 'urn:test:data:2']);
    expect(actions).toEqual(['Edited TechnicalData ID']);
  });

  it('edits the shell and asset IDs separately', () => {
    open(product());
    fireEvent.change(screen.getByLabelText('Shell ID'), { target: { value: 'urn:test:shell' } });
    fireEvent.change(screen.getByLabelText('Global asset ID'), {
      target: { value: 'urn:test:asset' },
    });
    expect(shell().id).toBe('urn:test:shell');
    expect(shell().assetInformation.globalAssetId).toBe('urn:test:asset');
    expect(actions).toEqual(['Edited Shell ID', 'Edited Global asset ID']);
  });

  it('generates a new ID for the field whose button is used', () => {
    open(product());
    const before = shell().id;
    const field = screen.getByLabelText('Nameplate ID').closest<HTMLElement>('.field')!;
    fireEvent.click(within(field).getByRole('button', { name: 'New ID' }));
    expect(saved.environment.submodels![0].id).toMatch(/^urn:uuid:[0-9a-f-]{36}$/);
    expect(links()[0]).toBe(saved.environment.submodels![0].id);
    expect(saved.environment.submodels![1].id).toBe('urn:test:data');
    expect(shell().id).toBe(before);
    expect(actions).toEqual(['Generated Nameplate ID']);
  });

  it('changes the kind of asset and keeps an imported kind selectable', () => {
    const start = product();
    start.environment.assetAdministrationShells![0].assetInformation.assetKind = 'NotApplicable';
    open(start);
    const kind = screen.getByLabelText('Kind of asset');
    expect(kind).toHaveValue('NotApplicable');
    fireEvent.change(kind, { target: { value: 'Type' } });
    expect(shell().assetInformation.assetKind).toBe('Type');
    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
      'Individual unit · Instance',
      'Product type · Type',
    ]);
    expect(actions).toEqual(['Changed asset kind']);
  });

  it('marks only the field that has a problem', () => {
    open(product(), new Map([['submodels[1].id', { message: 'Provide a unique identifier.' }]]));
    const field = screen.getByLabelText('TechnicalData ID').closest('.field')!;
    expect(field).toHaveClass('invalid');
    expect(field).toHaveTextContent('Provide a unique identifier.');
    expect(document.querySelectorAll('.field.invalid')).toHaveLength(1);
  });

  it.each([
    ['shell', 'Shell ID'],
    ['asset', 'Global asset ID'],
    ['submodels[0].id', 'Nameplate ID'],
  ])('shows a problem reported for %s beside %s', (key, label) => {
    open(product(), new Map([[key, { message: 'Enter an absolute IRI.' }]]));
    const field = screen.getByLabelText(label).closest('.field')!;
    expect(field).toHaveClass('invalid');
    expect(field).toHaveTextContent('Enter an absolute IRI.');
    expect(document.querySelectorAll('.field.invalid')).toHaveLength(1);
    expect(document.getElementById('studio-' + key)).toBe(screen.getByLabelText(label));
  });

  it('relinks the shell to the submodels in model order', () => {
    const start = product();
    start.environment.assetAdministrationShells![0].submodels = [subRef('urn:test:gone')];
    open(start);
    fireEvent.click(screen.getByRole('button', { name: 'Relink shell to these submodels' }));
    expect(links()).toEqual(['urn:test:nameplate', 'urn:test:data']);
    expect(actions).toEqual(['Rebuilt shell links']);
  });

  it('offers to create a shell, linked to every submodel, when the product has none', () => {
    open(product(false));
    expect(screen.queryByLabelText('Shell ID')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Relink shell to these submodels' })).toBeNull();
    expect(screen.getByLabelText('Nameplate ID')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Create product shell' }));
    expect(links()).toEqual(['urn:test:nameplate', 'urn:test:data']);
    expect(screen.getByLabelText('Shell ID')).toHaveValue(shell().id);
    expect(actions).toEqual(['Created a shell']);
  });

  it('uses German labels and history entries', () => {
    open(product(), undefined, 'de');
    fireEvent.click(screen.getAllByRole('button', { name: 'Neue ID' })[0]);
    expect(screen.getByLabelText('Shell-ID')).toHaveValue(shell().id);
    expect(actions).toEqual(['Erstellt Shell-ID']);
  });

  it('keeps an optional product type ID and removes it when it is emptied', () => {
    open(product());
    const field = () => screen.getByLabelText('Product type ID');
    expect(field()).toHaveValue('');
    expect(field()).toHaveAccessibleDescription(/same ID for every unit/);
    fireEvent.change(field(), { target: { value: 'urn:uuid:type' } });
    expect(shell().assetInformation.assetType).toBe('urn:uuid:type');
    const asset = shell().assetInformation.globalAssetId;
    fireEvent.change(screen.getByLabelText('Kind of asset'), { target: { value: 'Type' } });
    expect(field()).toHaveValue('urn:uuid:type'); // a stated value is never hidden
    field().focus();
    fireEvent.change(field(), { target: { value: '' } });
    expect(field()).toHaveFocus(); // the person may still be typing
    const button = field().closest('.field')!.querySelector('button')!;
    fireEvent.focusOut(field(), { relatedTarget: button }); // on the way to "New ID"
    expect(button).toBeInTheDocument();
    act(() => screen.getByLabelText('Shell ID').focus());
    expect('assetType' in shell().assetInformation).toBe(false);
    expect(shell().assetInformation.globalAssetId).toBe(asset);
    // The global asset ID of a type is the type ID.
    expect(screen.queryByLabelText('Product type ID')).toBeNull();
  });
});
