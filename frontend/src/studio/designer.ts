import { buyerContract as limits, buyerLanguage, requestBytes, requestSize } from './buyerContract';
import clientRelease from './clientRelease.json';
import { knownLabel, label, formats, requirementLabels } from './language';
import { comparable } from './model';
import { operators, ruleCount, sameRequest } from './buyerRequest';
import { searchText } from './releaseSearch';
import type {
  Buyer,
  BuyerField,
  BuyerRequest,
  Catalogue,
  Code,
  FieldRule,
  GuideTerms,
  Locale,
  Operator,
} from './types';

type Text = (en: string, de: string) => string;
export const byteLength = (buyer: BuyerRequest) => requestBytes(JSON.stringify(buyer));

export function emptyRequest(): BuyerRequest {
  return {
    name: '',
    version: '1.0',
    template: 'any',
    target: '3.1',
    format: 'aasx-json',
    languages: [],
    require: [],
    schemaVersion: 2,
    guides: [],
  };
}
export function guideTerms(code: Code, catalogue: Catalogue): GuideTerms {
  const pins: Record<string, string> = clientRelease.buyerReleases;
  return { guide: code, version: catalogue[code].version, releaseHash: pins[code], rules: [] };
}
export function copyTerms(source: Buyer, catalogue: Catalogue): BuyerRequest {
  if (source.schemaVersion === 2) return structuredClone(source);
  const plate =
    source.template !== 'any' ||
    source.languages.length ||
    source.require.some((r) => ['serial', 'link', 'logo', 'marking'].includes(r));
  return {
    ...structuredClone(source),
    schemaVersion: 2,
    // Preserve all v1 conditions, including its single-nameplate check.
    guides: plate ? [guideTerms('02006', catalogue)] : [],
  };
}

export function nextRevision(buyer: Buyer, taken: Buyer[]) {
  const versions = new Set(taken.filter((r) => r.name === buyer.name).map((r) => r.version));
  const parts = /^(.*?)(\d{1,20})$/.exec(buyer.version);
  const prefix = parts ? parts[1] : buyer.version + '.';
  let i = parts ? BigInt(parts[2]) + 1n : 1n;
  let revision;
  do {
    revision = prefix + (i++).toString().padStart(parts?.[2].length ?? 0, '0');
  } while (versions.has(revision));
  return Array.from(revision).length <= limits.maxVersion ? revision : '';
}

export const releaseName = (g: Pick<GuideTerms, 'guide' | 'version'>) =>
  'IDTA ' + g.guide.split('@')[0] + ' · v' + g.version + (g.guide.endsWith('~pea') ? ' · PEA' : '');

export function fieldTitle(item: BuyerField, locale: Locale) {
  const original = item.labels[locale] || item.labels[locale === 'de' ? 'de-DE' : 'en-US'];
  const name = item.idShort && knownLabel(item.idShort, locale);
  if (name) return name;
  return original
    ? original[0].toLocaleUpperCase(locale) + original.slice(1)
    : item.idShort
      ? label(item.idShort, locale)
      : item.labels.en || item.field.split('.').pop()!;
}

export function fieldIndex(item: BuyerField) {
  return searchText(
    item.field,
    item.idShort ?? '',
    item.semanticId,
    item.unit ?? '',
    item.modelType,
    item.valueType ?? '',
    ...Object.values(item.labels),
    fieldTitle(item, 'en'),
    fieldTitle(item, 'de')
  );
}

export function changeOperator(rule: FieldRule, operator: Operator): FieldRule {
  if (operator === rule.operator) return rule;
  // Only preserve operands whose meaning is unchanged.
  const reuse =
    ['equals', 'oneOf'].includes(operator) && ['equals', 'oneOf'].includes(rule.operator);
  const values =
    operator === 'present' || operator === 'https'
      ? []
      : operator === 'between'
        ? ['', '']
        : reuse
          ? operator === 'equals'
            ? rule.values.slice(0, 1)
            : rule.values
          : [''];
  return { ...rule, operator, values };
}

export function replaceRule(buyer: BuyerRequest, code: Code, field: string, value?: FieldRule) {
  return {
    ...buyer,
    guides: buyer.guides.map((group) => {
      if (group.guide !== code) return group;
      const index = group.rules.findIndex((r) => r.field === field);
      const rules = group.rules.slice();
      if (value) rules[index === -1 ? rules.length : index] = value;
      else if (index !== -1) rules.splice(index, 1);
      return { ...group, rules };
    }),
  };
}

export function packageProblem(buyer: BuyerRequest, t: Text) {
  if (
    !buyer.format.startsWith('aasx') &&
    buyer.require.some((r) => r === 'reader' || r === 'embedded')
  )
    return t(
      'Choose AASX for embedded files or an independent reader check.',
      'Für eingebettete Dateien oder eine unabhängige Prüfung AASX wählen.'
    );
  if (buyer.target === '3.0' && buyer.format === 'aasx-xml' && buyer.require.includes('reader'))
    return t(
      'BaSyx 2.1 cannot verify AAS 3.0 XML packages. Choose AASX with JSON or agree on AAS 3.1 before issuing this request.',
      'BaSyx 2.1 kann AAS 3.0 mit XML im Paket nicht prüfen. AASX mit JSON wählen oder vor der Ausgabe AAS 3.1 vereinbaren.'
    );
  if (
    buyer.languages.length > limits.maxLanguages ||
    buyer.languages.some((l) => !buyerLanguage.test(l)) ||
    new Set(buyer.languages).size !== buyer.languages.length
  )
    return t(
      `Use up to ${limits.maxLanguages} distinct language tags such as en or de-DE.`,
      `Bis zu ${limits.maxLanguages} verschiedene Sprachcodes wie en oder de-DE verwenden.`
    );
  return '';
}

export const measureRequest = (buyer: BuyerRequest) => ({
  bytes: byteLength(buyer),
  rules: ruleCount(buyer),
});

export function designProblem(
  buyer: BuyerRequest,
  originals: Buyer[],
  t: Text,
  measure = measureRequest(buyer)
) {
  if (
    ![buyer.name, buyer.version].every((s) => s.trim() && s.trim() === s) ||
    Array.from(buyer.name).length > limits.maxName ||
    Array.from(buyer.version).length > limits.maxVersion
  )
    return t(
      `Enter a request name and revision without outer spaces. Use up to ${limits.maxName} and ${limits.maxVersion} characters respectively.`,
      `Name und Version ohne äußere Leerzeichen eingeben. Maximal ${limits.maxName} Zeichen für den Namen und ${limits.maxVersion} für die Version.`
    );
  if (!buyer.guides.length)
    return t('Select at least one guide.', 'Mindestens eine Vorlage wählen.');
  if (buyer.guides.length > limits.maxGuides)
    return t(
      `Select at most ${limits.maxGuides} guides.`,
      `Höchstens ${limits.maxGuides} Vorlagen auswählen.`
    );
  if (
    originals.some(
      (p) => p.name === buyer.name && p.version === buyer.version && !sameRequest(p, buyer)
    )
  )
    return t(
      'This name and revision already identify different terms. Enter a new revision to keep the original.',
      'Zu diesem Namen und dieser Version gehören andere Vorgaben. Zum Erhalt des Originals eine neue Version eingeben.'
    );
  const problem = packageProblem(buyer, t);
  if (problem) return problem;
  if (measure.rules > limits.maxRules)
    return t(
      `Use at most ${limits.maxRules} field rules.`,
      `Höchstens ${limits.maxRules} Feldregeln verwenden.`
    );
  if (measure.bytes > limits.requestBytes)
    return t(
      `This request exceeds ${requestSize}. Shorten notes or split the request.`,
      `Diese Anfrage überschreitet ${requestSize}. Hinweise kürzen oder Anfrage aufteilen.`
    );
  const issue = firstRuleProblem(buyer, t);
  return issue ? [releaseName(issue.group), issue.field, issue.message].join(' · ') : '';
}

export function ruleProblem(r: FieldRule, t: Text) {
  if (Array.from(r.note).length > limits.maxNote)
    return t(
      `Shorten the supplier note to ${limits.maxNote} characters.`,
      `Lieferantenhinweis auf ${limits.maxNote} Zeichen kürzen.`
    );
  const { min, max } = limits.operators[r.operator];
  if (r.values.length < min || r.values.length > max) {
    if (max === 0)
      return t('Remove the values for this condition.', 'Werte für diese Bedingung entfernen.');
    if (max === 1) return t('Enter one value.', 'Einen Wert eingeben.');
    if (min === max) return t('Enter both limits.', 'Beide Grenzen eingeben.');
    return t(`Use ${min} to ${max} values.`, `${min} bis ${max} Werte verwenden.`);
  }
  if (r.values.some((v) => !v.trim())) return t('Complete each value.', 'Alle Werte eingeben.');
  if (r.values.some((v) => Array.from(v).length > limits.maxValue))
    return t(
      `Use at most ${limits.maxValue} characters per value.`,
      `Je Wert höchstens ${limits.maxValue} Zeichen verwenden.`
    );
  if (r.operator === 'languages' && r.values.some((v) => !buyerLanguage.test(v)))
    return t('Use language tags such as en or de-DE.', 'Sprachcodes wie en oder de-DE verwenden.');
  if (r.operator !== 'between' && new Set(r.values).size !== r.values.length)
    return t('Remove duplicate values.', 'Doppelte Werte entfernen.');
  return '';
}

export function firstRuleProblem(buyer: BuyerRequest, t: Text) {
  for (const group of buyer.guides) {
    for (const rule of group.rules) {
      const message = ruleProblem(rule, t);
      if (message) return { group, field: rule.field, message };
    }
  }
}

export interface TermChange {
  label: string;
  before?: string;
  after?: string;
}
function describe(rule: FieldRule, t: Text) {
  return [
    t(...operators[rule.operator]),
    ...rule.values.map((v) => JSON.stringify(v)),
    rule.severity === 'required' ? t('Required', 'Pflicht') : t('Recommended', 'Empfohlen'),
    rule.scope === 'every'
      ? t('Every occurrence', 'Jedes Vorkommen')
      : t('At least one per submodel', 'Mindestens einmal je Teilmodell'),
    rule.note && JSON.stringify(rule.note),
  ]
    .filter(Boolean)
    .join(' · ');
}

// Include array order in the comparison. Two guides sharing a semantic ID
// can have different rule paths and are compared using their release keys.
export function termChanges(source: Buyer, revised: Buyer, t: Text): TermChange[] {
  const changes: TermChange[] = [];
  function change(label: string, before?: string, after?: string) {
    if (before !== after) changes.push({ label, before, after });
  }
  change(t('Request name', 'Name der Anfrage'), source.name, revised.name);
  change(t('Revision', 'Version'), source.version, revised.version);
  change(
    t('File schema', 'Dateischema'),
    String(source.schemaVersion),
    String(revised.schemaVersion)
  );
  change(t('Format', 'Format'), formats[source.format], formats[revised.format]);
  change('AAS', source.target, revised.target);
  const plate = (b: Buyer) =>
    b.template === 'any' ? t('Any', 'Beliebig') : 'Digital Nameplate v4.0';
  change(t('Template restriction', 'Vorlagenvorgabe'), plate(source), plate(revised));
  const join = (values: string[]) => values.join(' · ') || '—';
  change(
    t('Product name languages', 'Sprachen für Produktnamen'),
    join(source.languages),
    join(revised.languages)
  );
  const terms = (b: Buyer) => join(b.require.map((r) => t(...requirementLabels[r])));
  change(t('Package terms', 'Paketvorgaben'), terms(source), terms(revised));
  const groups = (b: Buyer) =>
    new Map((b.schemaVersion === 2 ? b.guides : []).map((g) => [g.guide, g]));
  const a = groups(source),
    b = groups(revised);
  const keys = (entries: Map<Code, GuideTerms>) => Array.from(entries.keys());
  // Membership is reported below. Also show relative moves among retained entries.
  const shared = <K extends string>(x: Map<K, unknown>, y: Map<K, unknown>) =>
    join([...x.keys()].filter((key) => y.has(key)));
  change(t('Guide order', 'Reihenfolge der Vorlagen'), shared(a, b), shared(b, a));
  for (const key of new Set([...keys(a), ...keys(b)])) {
    const left = a.get(key),
      right = b.get(key);
    if (comparable(left) === comparable(right)) continue;
    const version = (g?: GuideTerms) => g && releaseName(g) + ' · ' + g.releaseHash;
    change(t('Guide', 'Vorlage') + ' · ' + key, version(left), version(right));
    const rules = (g?: GuideTerms) => new Map((g?.rules ?? []).map((r) => [r.field, r]));
    const oldRules = rules(left),
      newRules = rules(right);
    change(
      key + ' · ' + t('Rule order', 'Regelreihenfolge'),
      shared(oldRules, newRules),
      shared(newRules, oldRules)
    );
    for (const field of new Set([...oldRules.keys(), ...newRules.keys()])) {
      const old = oldRules.get(field),
        next = newRules.get(field);
      change(key + ' · ' + field, old && describe(old, t), next && describe(next, t));
    }
  }
  return changes;
}
