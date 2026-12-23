import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { afterEach, expect, it, vi } from 'vitest';
import App from './App';
import { useFormOptions } from './components/AASRenderer/FormOptionsContext';

vi.mock('./hooks/useTemplateSelection', () => ({
  useTemplateSelection: () => ({
    selectedTemplate: { name: 'Nameplate' },
    selectedVersion: '3.0',
    templateStatus: 'published',
    versions: { items: [] },
    selectTemplate: () => {},
    selectVersion: () => {},
  }),
}));
vi.mock('./hooks/useSubmodelForm', () => ({
  useSubmodelForm: () => ({
    form: useForm(),
    schema: {
      idShort: 'Nameplate',
      template: { version: '3.0', documents: {} },
      elements: [{ idShort: 'Power', modelType: 'Property' }],
    },
  }),
}));
vi.mock('./hooks/useDraftRevisions', () => ({ useDraftRevisions: () => ({ revisions: [] }) }));
vi.mock('./hooks/useDataspaceSwitch', () => ({ useDataspaceSwitch: () => ({}) }));
vi.mock('./tools/hooks/useTools', () => ({
  useTools: () => ({
    wizardSteps: [{ id: 5, name: 'Fill fields', toolId: null, enabled: true }],
    utilityTools: [],
    isToolEnabled: () => false,
  }),
}));
vi.mock('./components/TemplateSelector', () => ({
  default: ({ onSelect }: { onSelect: (template: object) => void }) => (
    <button type="button" onClick={() => onSelect({ name: 'Nameplate' })}>
      Nameplate
    </button>
  ),
}));
vi.mock('./components/PassportMode', () => ({
  PassportView: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock('./services/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./services/api')>()),
  getPublicSettings: async () => null,
}));
vi.mock('./components/AASRenderer', () => ({
  default: function Field() {
    return <output>{useFormOptions().templateFile}</output>;
  },
}));
afterEach(cleanup);

it('gives the fields the package of the template, for the concepts it describes', () => {
  const { container } = render(<App />);
  fireEvent.click(screen.getByRole('button', { name: 'Nameplate' }));
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
  expect(container.querySelector('.submodel-elements output')!.textContent).toMatch(
    /\/api\/templates\/Nameplate\/documents\/aasx\?status=published&version=3\.0$/
  );
});
