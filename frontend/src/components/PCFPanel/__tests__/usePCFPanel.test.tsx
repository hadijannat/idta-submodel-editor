import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import { useFieldArray, useForm } from 'react-hook-form';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { SubmodelFormData } from '../../../types/aas-elements';
import { PCF_SEMANTIC_IDS } from '../../../types/pcf';
import type { SubmodelUISchema, UIElementSchema } from '../../../types/ui-schema';
import { calculatePCF, checkPCFHealth } from '../../../services/pcfApi';
import PCFPanel from '../index';
import { usePCFPanel } from '../usePCFPanel';

vi.mock('../../../services/pcfApi');

const element = (
  idShort: string,
  modelType: UIElementSchema['modelType'],
  semanticId: string | null = null,
  more: Partial<UIElementSchema> = {}
): UIElementSchema => ({
  idShort,
  modelType,
  semanticId,
  semanticLabel: null,
  description: null,
  qualifiers: [],
  cardinality: '[1]',
  category: null,
  ...more,
});

const property = (idShort: string, semanticId: string | null = null) =>
  element(idShort, 'Property', semanticId);

const list = (idShort: string, elements: UIElementSchema[], semanticId: string | null = null) =>
  element(idShort, 'SubmodelElementList', semanticId, {
    itemTemplate: element('Item', 'SubmodelElementCollection', null, { elements }),
  });

// The parts of IDTA 02023 that the panel fills in, plus a list of activities.
const schema = {
  semanticId: PCF_SEMANTIC_IDS.CarbonFootprint,
  elements: [
    list('ProductCarbonFootprints', [
      property('PcfCO2eq', PCF_SEMANTIC_IDS.PcfCO2eq),
      property('ReferenceImpactUnitForCalculation', PCF_SEMANTIC_IDS.ReferenceImpactUnitForCalculation),
      property('QuantityOfMeasureForCalculation', PCF_SEMANTIC_IDS.QuantityOfMeasureForCalculation),
      { ...property('PublicationDate', PCF_SEMANTIC_IDS.PublicationDate), inputType: 'datetime-local' },
      element('LifeCyclePhases', 'SubmodelElementList', PCF_SEMANTIC_IDS.LifeCyclePhases),
      list('PCFActivities', ['ActivityName', 'ActivityQuantity', 'ActivityUnit'].map((n) => property(n))),
    ]),
  ],
} as unknown as SubmodelUISchema;

const footprint = (unit: string, phases: string[]) => ({
  elements: {
    PcfCO2eq: { value: '1' },
    ReferenceImpactUnitForCalculation: { value: unit },
    QuantityOfMeasureForCalculation: { value: '5' },
    PublicationDate: { value: '2026-01-01' },
    LifeCyclePhases: { items: phases.map((value) => ({ value })) },
    PCFActivities: { items: [] },
  },
});

const open = (items: unknown[]) =>
  renderHook(() => {
    const form = useForm<SubmodelFormData>({
      defaultValues: {
        elements: { ProductCarbonFootprints: { items } },
      } as unknown as SubmodelFormData,
    });
    // The list in the form, which adds and removes footprints beside the panel.
    const list = useFieldArray({
      control: form.control,
      name: 'elements.ProductCarbonFootprints.items' as never,
    });
    return { form, list, panel: usePCFPanel({ schema, form }) };
  }).result;

type View = ReturnType<typeof open>;
const items = (view: View) =>
  view.current.form.getValues('elements.ProductCarbonFootprints.items' as never) as unknown as unknown[];

const calculate = async (view: View) => {
  act(() => view.current.panel.addActivity({ name: 'Power', quantity: 20, unit: 'kWh' }));
  await act(() => view.current.panel.calculate());
};

beforeEach(() => {
  vi.mocked(checkPCFHealth).mockResolvedValue({} as never);
  vi.mocked(calculatePCF).mockImplementation(async ({ activities }) => ({
    activities: activities.map((a) => ({ ...a, co2e_kg: 5 })),
    total_co2e_kg: 5,
    warnings: [],
  }) as never);
});

describe('usePCFPanel with a list of footprints', () => {
  it('shows what the chosen footprint holds', async () => {
    const view = open([footprint('piece', ['A1']), footprint('kg', ['A1', 'A2'])]);
    await waitFor(() => expect(view.current.panel.instanceCount).toBe(2));
    expect(view.current.panel).toMatchObject({
      referenceUnit: 'piece',
      referenceQuantity: '5',
      publicationDate: '2026-01-01',
      lifeCyclePhaseCount: 1,
    });
    act(() => view.current.panel.setActiveInstanceIndex(1));
    expect(view.current.panel).toMatchObject({ referenceUnit: 'kg', lifeCyclePhaseCount: 2 });
  });

  it('writes into the chosen footprint and nowhere else', async () => {
    const view = open([footprint('piece', []), footprint('kg', [])]);
    await waitFor(() => expect(view.current.panel.instanceCount).toBe(2));
    act(() => view.current.panel.setActiveInstanceIndex(1));
    act(() => view.current.panel.setReferenceUnit('t'));
    act(() => view.current.panel.setReferenceQuantity('7'));
    act(() => view.current.panel.setPublicationDate('2026-12-23'));
    await calculate(view);
    act(() => view.current.panel.applyToForm());

    expect(view.current.panel.error).toBeNull();
    const [first, second] = items(view) as ReturnType<typeof footprint>[];
    expect(first).toEqual(footprint('piece', []));
    expect(Object.keys(second)).toEqual(['elements']);
    expect(second.elements).toMatchObject({
      PcfCO2eq: { value: '5' },
      ReferenceImpactUnitForCalculation: { value: 't' },
      QuantityOfMeasureForCalculation: { value: '7' },
      PublicationDate: { value: '2026-12-23' },
      PCFActivities: { items: [{ elements: { ActivityName: { value: 'Power' } } }] },
    });
  });

  it('follows footprints that are added and removed in the form', async () => {
    const view = open([]);
    expect(view.current.panel.instanceCount).toBe(0);
    act(() => view.current.list.append([footprint('piece', []), footprint('kg', ['A1'])] as never));
    expect(view.current.panel).toMatchObject({ instanceCount: 2, referenceUnit: 'piece' });

    act(() => view.current.panel.setActiveInstanceIndex(1));
    act(() => view.current.list.remove(0));
    expect(view.current.panel).toMatchObject({
      instanceCount: 1,
      activeInstanceIndex: 0,
      referenceUnit: 'kg',
      lifeCyclePhaseCount: 1,
    });
    act(() => view.current.panel.setReferenceUnit('t'));
    expect(items(view)).toMatchObject([
      { elements: { ReferenceImpactUnitForCalculation: { value: 't' } } },
    ]);

    act(() => view.current.list.remove(0));
    expect(view.current.panel).toMatchObject({ instanceCount: 0, referenceUnit: '' });
  });

  it('does not choose a footprint that is added after the chosen one was removed', () => {
    const view = open([footprint('piece', []), footprint('kg', [])]);
    act(() => view.current.panel.setActiveInstanceIndex(1));
    act(() => view.current.list.remove(1));
    act(() => view.current.list.append(footprint('t', []) as never));
    expect(view.current.panel).toMatchObject({
      instanceCount: 2,
      activeInstanceIndex: 0,
      referenceUnit: 'piece',
    });
  });

  it('shows a change made in the form', () => {
    const view = open([footprint('piece', [])]);
    act(() =>
      view.current.form.setValue(
        'elements.ProductCarbonFootprints.items.0.elements.ReferenceImpactUnitForCalculation.value' as never,
        'kg' as never
      )
    );
    expect(view.current.panel.referenceUnit).toBe('kg');
  });

  it('shows a publication date that has a time', async () => {
    const item = footprint('kg', []);
    item.elements.PublicationDate.value = '2026-01-01T08:30';
    const { current } = open([item]);
    render(<PCFPanel schema={schema} form={current.form} />);
    const field = (await screen.findByLabelText('Publication date')) as HTMLInputElement;
    await waitFor(() => expect(field.value).toBe('2026-01-01T08:30'));
  });

  it('does not make up a footprint when there is none', async () => {
    const view = open([]);
    await waitFor(() => expect(view.current.panel.instanceCount).toBe(0));
    await calculate(view);
    act(() => view.current.panel.applyToForm());
    expect(items(view)).toEqual([]);
    expect(view.current.panel.error).toMatch(/Add a ProductCarbonFootprint/);
  });
});
