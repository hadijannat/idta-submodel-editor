import { createContext, useCallback, useContext } from 'react';

export type Locale = 'en' | 'de';
export type Text = (en: string, de: string) => string;
export const Language = createContext<Locale>('en');
export function useText() {
  const locale = useContext(Language);
  return useCallback((en: string, de: string) => (locale === 'de' ? de : en), [locale]);
}
