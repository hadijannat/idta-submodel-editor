// SPDX-License-Identifier: MPL-2.0
import { useEffect, useRef, useState } from 'react';
import { readSnapshot } from './backup';
import { download } from './downloads';
import { size } from './fileData';
import { useText } from './locale';
import {
  checkAuthor,
  makeSnapshot,
  ProductBackupError,
  type ProductSnapshot,
} from './productBackup';
import type { Draft } from './types';
import { Feedback, FilePicker, Modal } from './ui';

interface Props {
  drafts: Draft[];
  verify: (products: Draft[]) => Promise<void>;
  restore: (products: Draft[]) => Promise<boolean>;
  close: () => void;
}

export default function ProductBackupDialog({ drafts, verify, restore, close }: Props) {
  const t = useText();
  const controller = useRef<AbortController | null>(null);
  const [backup, setBackup] = useState<ProductSnapshot>();
  const [file, setFile] = useState<File>();
  const [expected, setExpected] = useState('');
  const [products, setProducts] = useState<Draft[]>();
  const [busy, setBusy] = useState('');
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');
  const exporting = drafts.length > 0;
  useEffect(() => () => controller.current?.abort(), []);

  function message(problem: unknown) {
    const general = t(
      'Check the session and browser storage. Reload if another tab changed the products.',
      'Anmeldung und Browserspeicher prüfen. Bei Änderungen in einem anderen Tab neu laden.'
    );
    if (!(problem instanceof ProductBackupError)) return general;
    const prefix = problem.row ? t('Product ', 'Produkt ') + problem.row + ' · ' : '';
    return (
      prefix +
      {
        size: t(
          'Choose 1–100 products totalling up to 35 MiB. Larger sets need individual draft backups.',
          '1–100 Produkte mit insgesamt bis zu 35 MiB wählen. Größere Bestände einzeln sichern.'
        ),
        shape: t(
          'Choose a complete product backup created by Studio.',
          'Eine vollständige Produktsicherung aus Studio wählen.'
        ),
        changed: t(
          'The backup and checksum do not match. Check both originals.',
          'Sicherung und Prüfsumme stimmen nicht überein. Beide Originale prüfen.'
        ),
        owner: t(
          'Open this backup with the original Studio account.',
          'Diese Sicherung mit dem ursprünglichen Studio-Konto öffnen.'
        ),
        files: t(
          'An attachment has changed. Check the original file.',
          'Ein Anhang wurde geändert. Originaldatei prüfen.'
        ),
        validation: t(
          'The editor could not confirm the entire draft. No products were added.',
          'Der Entwurf konnte nicht vollständig geprüft werden. Keine Produkte hinzugefügt.'
        ),
        saved: t(
          'Restore stopped. Check storage and reload an empty workspace.',
          'Wiederherstellung gestoppt. Speicher prüfen und einen leeren Arbeitsbereich neu laden.'
        ),
      }[problem.issue]
    );
  }

  async function run(label: string, work: (signal: AbortSignal) => Promise<void>) {
    if (controller.current) return;
    const attempt = new AbortController();
    controller.current = attempt;
    setError('');
    setBusy(label);
    try {
      checkAuthor();
      await work(attempt.signal);
    } catch (problem) {
      if (!attempt.signal.aborted) setError(message(problem));
    } finally {
      if (!attempt.signal.aborted) {
        setBusy('');
        setSaving(false);
      }
      controller.current = null;
    }
  }

  function cancel() {
    if (!saving) {
      controller.current?.abort();
      close();
    }
  }

  const check = () =>
    run(t('Checking products…', 'Produkte werden geprüft…'), async (signal) => {
      await verify(drafts);
      if (signal.aborted) return;
      if (exporting) {
        const prepared = await makeSnapshot(drafts, signal);
        await verify(drafts);
        if (!signal.aborted) setBackup(prepared);
      } else if (file) {
        const checked = await readSnapshot(file, expected, signal, (n, total) => {
          if (!signal.aborted) setBusy(t('Checked ', 'Geprüft ') + n + ' / ' + total);
        });
        if (!signal.aborted) setProducts(checked);
      }
    });

  function saveFile(checksum: boolean) {
    if (!backup) return;
    void run(t('Preparing file…', 'Datei wird vorbereitet…'), async (signal) => {
      await verify(drafts);
      if (signal.aborted) return;
      checkAuthor();
      const stem = 'studio-products-' + backup.sha256.slice(0, 12);
      if (checksum) await download(stem + '.sha256.txt', backup.sha256 + '\n', 'text/plain');
      else await download(stem + '.studio-set.json', backup.document, 'application/json');
    });
  }

  function apply() {
    if (!products || saving) return;
    void run(t('Restoring products…', 'Produkte werden wiederhergestellt…'), async (signal) => {
      setSaving(true);
      if (!(await restore(products))) throw new ProductBackupError('saved');
      if (!signal.aborted) setDone(true);
    });
  }

  const summary = products
    ? {
        count: products.length,
        files: products.reduce((n, d) => n + d.files.length, 0),
        activity: products.reduce((n, d) => n + d.history.length, 0),
      }
    : backup;
  return (
    <Modal
      title={
        done
          ? t('Products restored', 'Produkte wiederhergestellt')
          : exporting
            ? t('Back up products', 'Produkte sichern')
            : t('Restore products', 'Produkte wiederherstellen')
      }
      onClose={cancel}
    >
      <div className="stack gap-sm">
        {done ? (
          <Feedback
            kind="ok"
            message={t(
              'All products are saved on this device. Review each package again before delivery.',
              'Alle Produkte sind auf diesem Gerät gespeichert. Vor der Lieferung jedes Paket erneut prüfen.'
            )}
          />
        ) : (
          <>
            <p>
              {t(
                'Includes drafts, attached files, activity and the requirements saved with each product. Saved profiles, spreadsheet mappings, undo data and previous approvals are excluded.',
                'Enthält Entwürfe, Anhänge, Verlauf und die Anforderungen jedes Produkts. Gespeicherte Profile, Spaltenzuordnungen, Rückgängig-Daten und frühere Freigaben sind ausgenommen.'
              )}
            </p>
            {exporting ? (
              <>
                <p>
                  {t(
                    'Keep this unencrypted file in approved private storage. Save its checksum separately. Restore into an empty workspace under the same sign-in.',
                    'Diese unverschlüsselte Datei geschützt ablegen. Prüfsumme getrennt sichern. In einem leeren Arbeitsbereich mit derselben Anmeldung wiederherstellen.'
                  )}
                </p>
                {!backup && (
                  <strong>
                    {drafts.length}{' '}
                    {t(
                      'products · up to 100 and 35 MiB total',
                      'Produkte · bis zu 100 und insgesamt 35 MiB'
                    )}
                  </strong>
                )}
              </>
            ) : products ? (
              <p>
                {t(
                  'All checks passed. Restore the entire set as new local drafts? No existing products can be overwritten.',
                  'Alle Prüfungen bestanden. Alle Produkte als neue lokale Entwürfe wiederherstellen? Vorhandene Produkte bleiben geschützt.'
                )}
              </p>
            ) : (
              <>
                <p>
                  {t(
                    'Choose the original backup and the checksum you kept separately. Checking sends each draft with its files to the configured editor service for validation. No product is saved until you confirm.',
                    'Originalsicherung und getrennt aufbewahrte Prüfsumme wählen. Zur Prüfung wird jeder Entwurf mit Anhängen an den konfigurierten Editor gesendet. Erst nach Bestätigung wird gespeichert.'
                  )}
                </p>
                <div className="row gap-sm wrap">
                  <FilePicker
                    label={t('Choose product backup', 'Produktsicherung wählen')}
                    accept=".json"
                    disabled={!!busy}
                    onFiles={([selected]) => {
                      setFile(selected);
                      setError('');
                    }}
                  />
                  {file && <span className="digest">{size(file.size)}</span>}
                  <FilePicker
                    label={t('Choose checksum', 'Prüfsumme wählen')}
                    accept=".txt"
                    disabled={!!busy}
                    onFiles={([selected]) => {
                      setExpected('');
                      void run(
                        t('Reading checksum…', 'Prüfsumme wird gelesen…'),
                        async (signal) => {
                          const value = selected.size <= 128 ? (await selected.text()).trim() : '';
                          if (!/^[a-f0-9]{64}$/.test(value))
                            throw new ProductBackupError('changed');
                          if (!signal.aborted) setExpected(value);
                        }
                      );
                    }}
                  />
                </div>
                <label className="stack gap-sm">
                  {t('SHA-256 checksum', 'SHA-256-Prüfsumme')}
                  <input
                    spellCheck={false}
                    autoComplete="off"
                    disabled={!!busy}
                    value={expected}
                    onChange={(event) => {
                      setExpected(event.target.value.trim());
                      setError('');
                    }}
                  />
                </label>
              </>
            )}
          </>
        )}
        {summary && (
          <div className="soft stack gap-sm">
            <strong>
              {t('Products', 'Produkte')} · {summary.count}
            </strong>
            <span>
              {t('Attachments', 'Anhänge')} · {summary.files} &nbsp;{' '}
              {t('Activity entries', 'Verlaufseinträge')} · {summary.activity}
            </span>
            {backup && (
              <>
                <span>{size(backup.document.size)}</span>
                <code className="digest">SHA-256 · {backup.sha256}</code>
              </>
            )}
          </div>
        )}
        <Feedback message={busy} kind="hint" />
        <Feedback message={error} />
        <div className="actions">
          <button className="button light" disabled={saving} onClick={cancel}>
            {done ? t('View products', 'Produkte anzeigen') : t('Cancel', 'Abbrechen')}
          </button>
          {done ? null : backup ? (
            <>
              <button className="button light" disabled={!!busy} onClick={() => saveFile(true)}>
                {t('Download checksum', 'Prüfsumme herunterladen')}
              </button>
              <button className="button primary" disabled={!!busy} onClick={() => saveFile(false)}>
                {t('Download backup', 'Sicherung herunterladen')}
              </button>
            </>
          ) : products ? (
            <button className="button primary" disabled={!!busy} onClick={apply}>
              {t('Restore all products', 'Alle Produkte wiederherstellen')}
            </button>
          ) : (
            <button
              className="button primary"
              disabled={!!busy || (!exporting && (!file || !/^[a-f0-9]{64}$/.test(expected)))}
              onClick={() => void check()}
            >
              {exporting
                ? t('Prepare backup', 'Sicherung vorbereiten')
                : t('Check all products', 'Alle Produkte prüfen')}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}
