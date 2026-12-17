import { standalone } from './runtime';

interface NativeShell {
  webkit?: {
    messageHandlers?: {
      saveFile?: { postMessage: (body: { name: string; data: string }) => Promise<boolean> };
      persistence?: { postMessage: (body: string) => void };
      printReport?: { postMessage: (body: string) => void };
    };
  };
}
const native = standalone ? (window as Window & NativeShell).webkit?.messageHandlers : undefined;
// Only the desktop bridge confirms a successful file write. A browser can
// still cancel the download after the anchor's click handler returns.
export const confirmsFileSave = !!native?.saveFile;

export function designPending(dirty: boolean) {
  native?.persistence?.postMessage(dirty ? 'buyer-edit' : 'buyer-clean');
}
export function persistenceStatus(state: 'saved' | 'saving' | 'error') {
  native?.persistence?.postMessage(state);
}
export function printReport() {
  if (native?.printReport) native.printReport.postMessage('report');
  else window.print();
}

export async function saveOnDesktop(name: string, file: Blob): Promise<boolean> {
  if (!native?.saveFile) return false;
  const reader = new FileReader();
  const data = await new Promise<string>((resolve, reject) => {
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
  try {
    return (await native.saveFile.postMessage({ name, data })) === true;
  } catch {
    return false;
  }
}
