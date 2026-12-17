import { confirmsFileSave, saveOnDesktop } from './desktop';

export async function download(
  name: string,
  content: BlobPart,
  type = 'application/octet-stream'
): Promise<boolean> {
  const file = new Blob([content], { type });
  if (confirmsFileSave) return saveOnDesktop(name, file);
  const url = URL.createObjectURL(file);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  try {
    document.body.appendChild(anchor);
    anchor.click();
  } finally {
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  return true;
}
export const saveJson = (name: string, data: unknown) =>
  download(name, JSON.stringify(data, null, 2), 'application/json');
