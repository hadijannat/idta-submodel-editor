import { buyerContract as limits } from './buyerContract';
import clientRelease from './clientRelease.json';
import { requirementLabels, formats } from './language';
import { comparable } from './model';
import type { Buyer, BuyerRequest, FieldRule, GuideTerms, Operator, Report } from './types';

export class BuyerProblem extends Error {
  readonly german: string;
  constructor(message: string, german: string) {
    super(message);
    this.german = german;
  }
}

export function buyerFeedback(problem: unknown, t: (en: string, de: string) => string) {
  if (problem instanceof BuyerProblem) return t(problem.message, problem.german);
  const message = problem instanceof Error ? problem.message : String(problem);
  if (message === 'The quantity agreement belongs to a different request.')
    return t(message, 'Die Messwertvereinbarung gehört zu einer anderen Anfrage.');
  if (message === 'Choose a valid, unambiguous quantity agreement.')
    return t(message, 'Eine gültige, eindeutige Messwertvereinbarung wählen.');
  if (message === 'Quantity checks require an AASX buyer delivery.')
    return t(message, 'Für die Messwertprüfung wird ein Kunden-ZIP mit einer AASX-Datei benötigt.');
  const guide =
    /^Guide (\d+) does not match an installed release\. Check its version and hash\.$/.exec(
      message
    );
  return guide
    ? t(
        message,
        'Vorlage ' +
          guide[1] +
          ' passt zu keiner installierten Version. Version und Prüfsumme prüfen.'
      )
    : message;
}

export const operators: Record<Operator, [string, string]> = {
  present: ['Has a value', 'Wert vorhanden'],
  equals: ['Equals', 'Ist gleich'],
  oneOf: ['One of', 'Einer der Werte'],
  between: ['Between, inclusive', 'Zwischen, einschließlich'],
  languages: ['Text in each language', 'Text in jeder Sprache'],
  mediaTypes: ['Allowed media types', 'Erlaubte Medientypen'],
  https: ['HTTPS link', 'HTTPS-Link'],
};

export function ruleCount(buyer: BuyerRequest) {
  return buyer.guides.reduce((sum, g) => sum + g.rules.length, 0);
}

export function sameRequest(a: Buyer, b: Buyer) {
  if (a.schemaVersion !== b.schemaVersion) return false;
  // v1 treated the two package checkbox lists as sets. Preserve v2's full
  // request, including the order of its rules and each supplier instruction.
  if (a.schemaVersion === 2) return comparable(a) === comparable(b);
  const legacy = (p: Buyer) => ({
    ...p,
    require: [...p.require].sort(),
    languages: [...p.languages].sort(),
  });
  return comparable(legacy(a)) === comparable(legacy(b));
}

export function matchesRelease(group: Pick<GuideTerms, 'guide' | 'releaseHash'>) {
  const pins: Record<string, string> = clientRelease.buyerReleases;
  return (
    !!group &&
    typeof group.guide === 'string' &&
    typeof group.releaseHash === 'string' &&
    pins[group.guide] === group.releaseHash
  );
}

function knownRule(rule: FieldRule) {
  return (
    !!rule &&
    typeof rule.field === 'string' &&
    !!rule.field &&
    typeof rule.note === 'string' &&
    typeof rule.operator === 'string' &&
    Object.prototype.hasOwnProperty.call(operators, rule.operator) &&
    (rule.severity === 'required' || rule.severity === 'recommended') &&
    (rule.scope === 'any' || rule.scope === 'every') &&
    Array.isArray(rule.values) &&
    rule.values.every((v) => typeof v === 'string')
  );
}

// The API validates structure, operands and cross-field constraints. Ensure that
// this client can identify the pinned guides and display every condition.
export function assertSupported(buyer: Buyer | null | undefined) {
  if (buyer == null) return;
  const legacy = buyer.schemaVersion === 1;
  if (
    (!legacy && buyer.schemaVersion !== 2) ||
    typeof buyer.name !== 'string' ||
    typeof buyer.version !== 'string' ||
    !['3.0', '3.1'].includes(buyer.target) ||
    !Object.prototype.hasOwnProperty.call(formats, buyer.format) ||
    !['any', '02006-4.0'].includes(buyer.template) ||
    !Array.isArray(buyer.require) ||
    !buyer.require.every(
      (r) => typeof r === 'string' && Object.prototype.hasOwnProperty.call(requirementLabels, r)
    ) ||
    !Array.isArray(buyer.languages) ||
    !buyer.languages.every((tag) => typeof tag === 'string') ||
    (legacy
      ? 'guides' in buyer
      : !Array.isArray(buyer.guides) ||
        !buyer.guides.length ||
        buyer.guides.length > limits.maxGuides ||
        !buyer.guides.every(
          (g) =>
            matchesRelease(g) &&
            g.version ===
              (g.guide.includes('@')
                ? g.guide.split('@')[1].split('~')[0]
                : clientRelease.quickStarts[g.guide as keyof typeof clientRelease.quickStarts]
                    ?.version) &&
            Array.isArray(g.rules) &&
            g.rules.length <= limits.maxRules &&
            g.rules.every(knownRule)
        ) ||
        ruleCount(buyer) > limits.maxRules)
  ) {
    throw new BuyerProblem(
      'This buyer request needs a matching version of Supplier Studio. Update and reopen the original file.',
      'Für diese Anfrage ist eine passende Version von Supplier Studio erforderlich. Aktualisieren und die Originaldatei erneut öffnen.'
    );
  }
}

export function assertEvaluation(buyer: BuyerRequest, report: Report) {
  const { requirements, buyerSha256 } = report;
  if (
    !report.buyer ||
    !sameRequest(report.buyer, buyer) ||
    !buyerSha256 ||
    !/^[0-9a-f]{64}$/.test(buyerSha256) ||
    buyer.target !== report.target ||
    buyer.format !== report.format
  )
    throw new BuyerProblem(
      'The review is for a different buyer request. Reopen the request and check again.',
      'Die Prüfung gehört zu einer anderen Kundenanfrage. Anfrage erneut öffnen und prüfen.'
    );
  if (
    typeof report.ready !== 'boolean' ||
    !Array.isArray(report.issues) ||
    (report.ready &&
      (report.roundtrip !== true ||
        !report.issues.every((issue) => issue?.severity === 'warning') ||
        (buyer.require.includes('reader') && report.reader?.status !== 'passed')))
  )
    throw new BuyerProblem(
      'The service returned an inconsistent delivery decision. Run the checks again.',
      'Die Lieferentscheidung ist widersprüchlich. Erneut prüfen.'
    );
  // An unreadable model cannot have been evaluated. Never accept a ready
  // response with absent, reordered or incomplete guide and field outcomes.
  if (!report.ready && !report.templates && !requirements) return;
  assertOutcomes(buyer, requirements, report.ready);
}

// A buyer can inspect a different serialization or revision. The field checks
// still describe the selected original in its exact guide and rule order.
export function assertOutcomes(
  buyer: BuyerRequest,
  requirements: Report['requirements'],
  passed: boolean
): asserts requirements is NonNullable<Report['requirements']> {
  const count = (n: number) => Number.isSafeInteger(n) && n >= 0;
  if (
    !Array.isArray(requirements) ||
    requirements.length !== buyer.guides.length ||
    !buyer.guides.every((g, i) => {
      const hit = requirements[i];
      return (
        hit?.guide === g.guide &&
        count(hit.matches) &&
        (!passed || hit.matches > 0) &&
        Array.isArray(hit.rules) &&
        hit.rules.length === g.rules.length &&
        g.rules.every((r, j) => {
          const row = hit.rules[j];
          return (
            row?.field === r.field &&
            typeof row.passed === 'boolean' &&
            typeof row.path === 'string' &&
            count(row.checked) &&
            count(row.satisfied) &&
            count(row.missing) &&
            row.satisfied + row.missing <= row.checked &&
            (!row.passed ||
              (hit.matches > 0 &&
                row.satisfied >= hit.matches &&
                (r.scope === 'any' || row.checked === row.satisfied))) &&
            (!passed || r.severity === 'recommended' || row.passed)
          );
        })
      );
    })
  )
    throw new BuyerProblem(
      'The service did not return a complete buyer review. Update the service and check again.',
      'Der Dienst hat die Kundenanforderungen nicht vollständig geprüft. Dienst aktualisieren und erneut prüfen.'
    );
}

export function plateLanguages(buyer: Buyer | null, field: string) {
  if (buyer?.schemaVersion !== 2) return [];
  const rules = buyer.guides.find((g) => g.guide === '02006')?.rules;
  return rules?.find((r) => r.field === field && r.operator === 'languages')?.values ?? [];
}

// Limit instant feedback to the single product identifier in the pinned nameplate.
// The server evaluates the complete request against all matching submodels.
export function requiresProductLink(buyer: Buyer) {
  if (buyer.require.includes('link')) return true;
  return (
    buyer.schemaVersion === 2 &&
    buyer.guides.some(
      (group) =>
        group.guide === '02006' &&
        group.version === clientRelease.quickStarts['02006'].version &&
        matchesRelease(group) &&
        group.rules.some(
          (rule) =>
            rule.field === 'UniqueProductIdentifier' &&
            rule.operator === 'https' &&
            rule.severity === 'required'
        )
    )
  );
}
