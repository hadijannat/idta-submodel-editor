// SPDX-License-Identifier: MPL-2.0
import type { ProposalState, Stage, StageName, StageState, Text } from './types';

export const stageName = (name: StageName, t: Text) =>
  ({
    stored: t('Stored in the repository', 'Im Repository gespeichert'),
    discoverable: t('Discoverable for the buyer', 'Für den Kunden auffindbar'),
    offered: t('Offered', 'Angeboten'),
    negotiated: t('Contract agreed', 'Vertrag vereinbart'),
    transferred: t('Transferred', 'Übertragen'),
    verified: t('Verified by the recipient', 'Vom Empfänger geprüft'),
    withdrawn: t('Withdrawn', 'Zurückgezogen'),
  })[name];

export const stateName = (state: StageState, t: Text) =>
  ({
    none: t('Not started', 'Nicht begonnen'),
    waiting: t('Waiting', 'Wartet'),
    reconciling: t('Pending reconciliation', 'Abgleich läuft'),
    confirmed: t('Confirmed', 'Bestätigt'),
    failed: t('Failed', 'Fehlgeschlagen'),
    lost: t('Remote state lost', 'Externer Stand verloren'),
    replaced: t('Replaced by a newer revision', 'Durch neuere Version ersetzt'),
    ended: t('Ended by withdrawal', 'Durch Rückzug beendet'),
  })[state];

export const proposalName = (state: ProposalState, t: Text) =>
  ({
    proposed: t('Waiting for approval', 'Wartet auf Freigabe'),
    approved: t('Approved, not handed over yet', 'Freigegeben, noch nicht übergeben'),
    rejected: t('Rejected', 'Abgelehnt'),
    'carried out': t('Approved', 'Freigegeben'),
    refused: t('Approval no longer valid', 'Freigabe nicht mehr gültig'),
  })[state];

/**
 * What the worker had to see of the participant without rights before it confirmed a step.
 * Only the evidence of real connectors says so, not that of a simulated worker.
 */
export function outsider({ stage, evidence }: Stage, t: Text) {
  if (stage === 'discoverable' && evidence?.denied === true)
    return t(
      'A third participant without access searched for it and found nothing.',
      'Ein dritter Teilnehmer ohne Zugriff hat danach gesucht und nichts gefunden.'
    );
  // These two results exist only after the same look into the catalogue.
  if (stage === 'offered' && typeof evidence?.offerId === 'string')
    return t(
      'A third participant without access asked for the offers and was shown none.',
      'Ein dritter Teilnehmer ohne Zugriff hat die Angebote abgefragt und keines gesehen.'
    );
  if (stage === 'withdrawn' && evidence?.offer === 'withdrawn')
    return t(
      'Neither the recipient nor a third participant sees the offer any more.',
      'Weder der Empfänger noch ein dritter Teilnehmer sieht das Angebot noch.'
    );
  return undefined;
}

/** What our server refuses or cannot do, in words that say what to do next. */
export function refusal(message: string, t: Text) {
  const outOfDate = t(
    'Another revision was published in the meantime. Propose this file again.',
    'Inzwischen wurde eine andere Version veröffentlicht. Bitte erneut vorschlagen.'
  );
  const later = t(
    'The approval is stored, but another step is still running. Publish it in a few minutes.',
    'Die Freigabe ist gespeichert, aber ein anderer Schritt läuft noch. Bitte in einigen Minuten veröffentlichen.'
  );
  const input = t(
    'The request was incomplete or malformed. Reload Studio and try again.',
    'Die Anfrage war unvollständig oder fehlerhaft. Bitte Studio neu laden und erneut versuchen.'
  );
  const unavailable = t(
    'The exchange service is unavailable. Try again later.',
    'Der Austauschdienst ist nicht verfügbar. Bitte später erneut versuchen.'
  );
  const gone = t(
    'This entry does not exist or was never published.',
    'Diesen Eintrag gibt es nicht, oder er wurde nie veröffentlicht.'
  );
  const other = t(
    'This shell ID belongs to another product. Check the IDs, then propose the file again.',
    'Diese Shell-ID gehört zu einem anderen Produkt. Bitte IDs prüfen und die Datei erneut vorschlagen.'
  );
  const known: Record<string, string> = {
    'own proposal': t(
      'Someone else has to approve what you proposed.',
      'Ihren Vorschlag muss eine andere Person freigeben.'
    ),
    'already proposed': t(
      'This exact file is already waiting for approval.',
      'Genau diese Datei wartet bereits auf Freigabe.'
    ),
    'too many proposals': t(
      'Too many proposals are waiting. Decide some of them first.',
      'Es warten zu viele Vorschläge. Bitte zuerst über einige entscheiden.'
    ),
    'already decided': t(
      'Someone has already decided this proposal.',
      'Über diesen Vorschlag wurde bereits entschieden.'
    ),
    'not approved': t(
      'This proposal has no valid approval.',
      'Für diesen Vorschlag gibt es keine gültige Freigabe.'
    ),
    'out of date': outOfDate,
    'approval is out of date': outOfDate,
    'approval was used before': outOfDate,
    'operation still leased': later,
    'operation differs': later,
    'epoch is not current': later,
    'terms changed': t(
      'The recipient or the policy has changed. Propose this file again.',
      'Empfänger oder Richtlinie haben sich geändert. Bitte erneut vorschlagen.'
    ),
    'access has ended': t(
      'The approved end of access has passed. If this proposal is still waiting, an approver has to reject it first. Then propose the file again with a later time. A published revision needs a new one.',
      'Das vorgesehene Ende des Zugriffs ist vorbei. Wartet dieser Vorschlag noch, muss ihn zuerst eine freigebende Person ablehnen. Danach bitte die Datei mit einem späteren Zeitpunkt erneut vorschlagen. Eine veröffentlichte Version braucht eine neue.'
    ),
    'the end of access is fixed': t(
      'This revision was published with another end of access. Propose a new revision to change it.',
      'Diese Version wurde mit einem anderen Ende des Zugriffs veröffentlicht. Zum Ändern bitte eine neue Version vorschlagen.'
    ),
    'approval is for another product': other,
    'product is known, name the revision it replaces': outOfDate,
    material_missing: t(
      'The stored files of this proposal are missing. Propose the file again.',
      'Die gespeicherten Dateien dieses Vorschlags fehlen. Bitte erneut vorschlagen.'
    ),
    material_mismatch: t(
      'A stored file is damaged. The operator has to restore or remove it. Then propose the file again.',
      'Eine gespeicherte Datei ist beschädigt. Der Betreiber muss sie wiederherstellen oder entfernen. Danach bitte erneut vorschlagen.'
    ),
    'approve older products again first': t(
      'An older product was approved without its shell ID. Approve that one again first.',
      'Ein älteres Produkt wurde ohne Shell-ID freigegeben. Bitte zuerst dieses erneut freigeben.'
    ),
    'revision differs': t(
      'This file was checked with other rules before. Propose it again as a new revision.',
      'Diese Datei wurde früher nach anderen Regeln geprüft. Bitte als neue Version vorschlagen.'
    ),
    'no connector registered': t(
      'The approval is stored. The operator has to register the connectors first. Then publish it.',
      'Die Freigabe ist gespeichert. Der Betreiber muss zuerst die Konnektoren anmelden. Danach veröffentlichen.'
    ),
    'revision withdrawn': t(
      'This revision was withdrawn and cannot be published again.',
      'Diese Version wurde zurückgezogen und kann nicht erneut veröffentlicht werden.'
    ),
    'already withdrawn': t(
      'This revision is already being withdrawn.',
      'Diese Version wird bereits zurückgezogen.'
    ),
    'not an ended request': t(
      'This request has not ended, or someone has already asked again.',
      'Diese Anfrage ist nicht beendet, oder jemand hat bereits erneut angefragt.'
    ),
    'not found': gone,
    'unknown operation': gone,
    'unknown revision': gone,
    'Not found': gone,
    'invalid person': t(
      'Your account has an unusable name. Ask the operator.',
      'Ihr Konto hat einen unbrauchbaren Namen. Bitte den Betreiber fragen.'
    ),
    'invalid reason': t('Enter a reason.', 'Bitte eine Begründung eingeben.'),
    'invalid decision': input,
    'invalid shell': input,
    'invalid terms': input,
    'Invalid request': input,
    'Unsupported media type': input,
    Forbidden: t('Your account may not do this.', 'Ihr Konto darf das nicht.'),
    'The product does not meet this buyer request': t(
      'The product does not meet this buyer request. Check that the request file is the one you applied.',
      'Das Produkt erfüllt diese Kundenanfrage nicht. Bitte prüfen, ob es die angewendete Anfragedatei ist.'
    ),
    'The files could not be read': t(
      'The server could not read the product or the buyer request.',
      'Der Server konnte das Produkt oder die Kundenanfrage nicht lesen.'
    ),
    'Publish one product with one shell at a time': t(
      'Publish one product with one shell at a time.',
      'Bitte jeweils ein Produkt mit einer Shell veröffentlichen.'
    ),
    'Exchange store unavailable': unavailable,
    'The exchange service is unavailable': unavailable,
    'The exchange service could not complete this request': unavailable,
    'Sign-in was not completed in five minutes': t(
      'Sign-in was not completed in five minutes.',
      'Die Anmeldung wurde nicht innerhalb von fünf Minuten abgeschlossen.'
    ),
    'The sign-in service is unavailable': t(
      'The sign-in service is unavailable.',
      'Der Anmeldedienst ist nicht verfügbar.'
    ),
    'The sign-in service must use HTTPS': t(
      'The sign-in service must use HTTPS. Ask the operator.',
      'Der Anmeldedienst muss HTTPS verwenden. Bitte den Betreiber fragen.'
    ),
    'The sign-in service has another identity than configured': t(
      'The sign-in service has another identity than configured. Ask the operator.',
      'Der Anmeldedienst hat eine andere Identität als eingestellt. Bitte den Betreiber fragen.'
    ),
  };
  const beyond = /^The connectors do not enforce: (.+)\.$/.exec(message);
  if (beyond)
    return (
      t(
        'The connectors do not enforce these terms, so they cannot be offered: ',
        'Diese Bedingungen setzen die Konnektoren nicht durch, sie können daher nicht angeboten werden: '
      ) + beyond[1]
    );
  return known[message.replace(/^Refused: |\.$/g, '')] ?? message;
}
