// SPDX-License-Identifier: MPL-2.0
/** Inspect a snapshot of the draft model. File handles and bytes stay in the browser. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import { validateFormData } from '../services/api';
import type { SubmodelFormData } from '../types/aas-elements';
import type { SubmodelUISchema } from '../types/ui-schema';

export interface FileSource {
  name?: string;
  status?: 'published' | 'deprecated';
  version?: string | null;
}

type Review =
  | { state: 'idle' | 'checking' | 'changed' }
  | { state: 'error'; message: string }
  | { state: 'ready'; issues: NonNullable<SubmodelUISchema['fileIssues']> };

export function useFileReferenceReview(
  form: UseFormReturn<SubmodelFormData>,
  schema: SubmodelUISchema | null,
  { name, status, version }: FileSource
) {
  const request = useRef<symbol | null>(null);
  const [result, setResult] = useState<Review>({ state: 'idle' });
  useEffect(() => {
    setResult({ state: 'idle' });
    const subscription = form.watch(() => {
      request.current = null;
      setResult(old => old.state === 'idle' || old.state === 'changed' ? old : { state: 'changed' });
    });
    return () => {
      request.current = null;
      subscription.unsubscribe();
    };
  }, [form, schema, name, status, version]);

  const digest = schema?.templateSha256;
  const inspect = useCallback(async () => {
    if (!name || !digest) {
      setResult({ state: 'error', message: 'Reload the template to check this source version.' });
      return;
    }
    const token = Symbol();
    request.current = token;
    setResult({ state: 'checking' });
    try {
      const { elements, metadata } = form.getValues();
      const data = await validateFormData(name, { elements, metadata }, status, version, digest);
      if (token !== request.current) return;
      if (!data.valid) {
        setResult({ state: 'error', message: 'Validate the form and resolve its errors before checking references.' });
      } else if (data.fileReview?.templateSha256 !== digest || !Array.isArray(data.fileReview.issues)) {
        setResult({ state: 'error', message: 'The current source could not be confirmed. Reload this version.' });
      } else {
        setResult({ state: 'ready', issues: data.fileReview.issues });
      }
    } catch (reason) {
      if (token !== request.current) return;
      setResult({
        state: 'error',
        message: reason instanceof Error ? reason.message : 'The reference check failed. Try again.',
      });
    }
  }, [form, name, status, version, digest]);

  return useMemo(() => ({ result, inspect }), [result, inspect]);
}
