import type { Code, QuickCode } from './types';

export const starts: Record<QuickCode, [string, string]> = {
  '02006': ['Digital nameplate', 'Digitales Typenschild'],
  '02003': ['Technical data', 'Technische Daten'],
  '02004': ['Handover documents', 'Übergabedokumente'],
  '02034': ['Material master data', 'Materialstammdaten'],
  '02066': ['Manufacturing KPIs', 'Produktionskennzahlen'],
};

export function guideIcon(code: Code) {
  switch (code) {
    case '02006':
      return 'cube';
    case '02003':
      return 'filters';
    case '02034':
      return 'layers';
    case '02066':
      return 'table';
    default:
      return 'file';
  }
}
