export async function hash(data: Uint8Array<ArrayBuffer>) {
  if (!globalThis.crypto?.subtle) throw new Error('Use HTTPS or localhost for verified downloads.');
  const result = await crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(result), (b) => b.toString(16).padStart(2, '0')).join('');
}
