import { cleanup, render, screen } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import type { ReactNode } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { DEFAULT_FORM_OPTIONS, FormOptionsContext } from '../FormOptionsContext';
import { ListField } from '../ListField';
import { MultiLangField } from '../MultiLangField';
import { PropertyField } from '../PropertyField';
import { ReferenceField } from '../ReferenceField';
import type { UIElementSchema } from '../../../types/ui-schema';

vi.mock('../../semantic/SemanticField', () => ({
  default: (props: object) => <output>{JSON.stringify(props)}</output>,
}));
afterEach(cleanup);

const schema: UIElementSchema = {
  idShort: 'Field',
  modelType: 'Property',
  semanticId: 'urn:template',
  semanticIdListElement: 'urn:template:entry',
  semanticLabel: null,
  description: null,
  qualifiers: [],
  cardinality: '[1]',
  category: null,
  supportedLanguages: ['en'],
  items: [],
};
const common = { label: 'Field', schema, required: false };

it.each<[string, ReactNode, string, string]>([
  [
    'a property',
    <PropertyField key="p" {...common} path="f.value" />,
    'f.semanticId',
    'urn:template',
  ],
  [
    'a text in several languages',
    <MultiLangField key="m" {...common} path="f.value" />,
    'f.semanticId',
    'urn:template',
  ],
  [
    'a reference',
    <ReferenceField key="r" {...common} path="f.value" />,
    'f.semanticId',
    'urn:template',
  ],
  [
    'the entries of a list',
    <ListField key="l" {...common} path="f" depth={0} renderItem={() => null} />,
    'f.semanticIdListElement',
    'urn:template:entry',
  ],
])('tells the lookup what the template gave %s', (_, field, name, given) => {
  function Form({ children }: { children: ReactNode }) {
    const form = useForm({ defaultValues: { f: { value: '', items: [] } } });
    return <FormProvider {...form}>{children}</FormProvider>;
  }
  render(
    <FormOptionsContext.Provider value={{ ...DEFAULT_FORM_OPTIONS, showSemantic: true }}>
      <Form>{field}</Form>
    </FormOptionsContext.Provider>
  );
  expect(JSON.parse(screen.getByRole('status').textContent!)).toMatchObject({ name, given });
});
