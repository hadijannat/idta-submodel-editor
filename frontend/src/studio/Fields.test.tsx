// @vitest-environment node
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { Help } from './Fields';

function help(code: string, idShort: string) {
  return renderToStaticMarkup(
    <Help el={{ idShort, modelType: 'Property' }} code={code} close={() => {}} />
  );
}

describe('Field guides for imported properties', () => {
  it.each(['02034', '02006'])('keeps extension names separate from %s help', (code) => {
    for (const id of ['constructor', 'toString', '__proto__']) {
      const html = help(code, id);
      expect(html).toContain(id);
      expect(html).not.toContain('#page=');
      expect(html).not.toContain('native code');
    }
  });

  it('only offers material guidance inside the materials guide', () => {
    expect(help('02034', 'MaterialNumber')).toContain('including any leading zeros');
    expect(help('02006', 'MaterialNumber')).not.toContain('including any leading zeros');
  });
});
