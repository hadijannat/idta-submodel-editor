// SPDX-License-Identifier: MPL-2.0
import { useCallback, useEffect, useRef, useState } from 'react';
import { getFeatureFlags, updateFeatureFlags } from '../services/settingsApi';

export interface DataspaceSwitch {
  /** The stored switch as the backend last reported it, or null before it has answered. */
  enabled: boolean | null;
  updating: boolean;
  error: string | null;
  /** Store the given value, then run `onStored`. */
  store: (enabled: boolean) => Promise<void>;
}

/**
 * The Dataspace Publishing switch as the backend stores it.
 *
 * The card reads the switch itself and stores the value it names. The tool
 * list is fetched separately and can be older than the stored switch, so
 * inverting what it says could store the value that is already there.
 */
export function useDataspaceSwitch(onStored: () => Promise<void>): DataspaceSwitch {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [updating, setUpdating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A value stored from this page is newer than the answer to an earlier read.
  const hasStored = useRef(false);

  useEffect(() => {
    let current = true;
    getFeatureFlags()
      .then((flags) => {
        if (current && !hasStored.current) setEnabled(flags.dataspace_enabled);
      })
      .catch(() => {
        // The card then shows what the tool list says.
      });
    return () => {
      current = false;
    };
  }, []);

  const store = useCallback(
    async (target: boolean) => {
      setUpdating(true);
      setError(null);
      try {
        const flags = await updateFeatureFlags({ dataspace_enabled: target });
        hasStored.current = true;
        setEnabled(flags.dataspace_enabled);
        await onStored();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to update dataspace setting');
      } finally {
        setUpdating(false);
      }
    },
    [onStored]
  );

  return { enabled, updating, error, store };
}
