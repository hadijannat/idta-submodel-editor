// SPDX-License-Identifier: MPL-2.0
import type { ConformanceCheckResult } from '../../services/api';

/** Explain observed AAS 3.0 checks without inferring a fix or changing the verdict. */
export function compatibilityAdvice(result?: ConformanceCheckResult | null): string[] {
  if (!result || result.passed || result.engine_version !== 'aas-test-engines 1.0.3'
    || (result.format !== 'aasx' && result.format !== 'json')) return [];

  const advice = new Set<string>();
  for (const { message } of result.errors) {
    if (message === "invalid namespace, got '{https://admin-shell.io/aas/3/1}environment' @ /") {
      advice.add('The AAS 3.0 checker could not read this 3.1 file. Confirm the receiving version and check the file with a reader for that version.');
    } else if (message.startsWith('Missing attribute contentType @ /submodels/')) {
      advice.add('Check the media type of the file or binary content at the reported path. Use the actual format of the intended attachment.');
    } else if (message.startsWith('Missing attribute first @ /submodels/')
      || message.startsWith('Missing attribute second @ /submodels/')) {
      advice.add('Check both relationship endpoints. Supply the actual references, or ask for an approved source compatible with this receiver.');
    } else if (message.startsWith('Constraint AASd-002 violated: idShort shall match [a-zA-Z][a-zA-Z0-9_]* @ /')) {
      advice.add('Check idShort against the AAS 3.0 naming rule. A hyphen can cause this failure. Review all references with the publisher before renaming a field.');
    } else if (message.startsWith('Cannot convert to string: must be a Property @ /ContactInformation/')
      && message.endsWith('/AvailableTime')) {
      advice.add('Check the Contact Information profile. The AAS 3.0 checker expects a Property for AvailableTime. Preserve translations when choosing a compatible source.');
    } else if (message.includes(' is not a valid RoleOfContactPerson @ /ContactInformation/')
      && message.endsWith('/RoleOfContactPerson')) {
      advice.add('Confirm the role code for this contact against the permitted values in the requested profile.');
    }
  }
  return [...advice];
}
