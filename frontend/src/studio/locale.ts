import { createContext, useCallback, useContext } from 'react';
import type { Locale } from './types';
export const Language = createContext<Locale>('en');
export function useText() {
  const locale = useContext(Language);
  return useCallback((en: string, de: string) => (locale === 'de' ? de : en), [locale]);
}
