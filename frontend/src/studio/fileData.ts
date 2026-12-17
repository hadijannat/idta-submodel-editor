export function bytes(data: string): Uint8Array<ArrayBuffer> {
  const decoded = atob(data);
  const buffer = new Uint8Array(decoded.length);
  for (let i = 0; i < decoded.length; i++) buffer[i] = decoded.charCodeAt(i);
  return buffer;
}

export function filename(label: string) {
  return (
    label
      .replace(/[^A-Za-z0-9._-]+/g, '-')
      .replace(/^[.-]+|[.-]+$/g, '')
      .slice(0, 100) || 'product'
  );
}

export function size(bytes: number) {
  return bytes < 1024
    ? bytes + ' B'
    : bytes < 1048576
      ? (bytes / 1024).toFixed(1) + ' KB'
      : (bytes / 1048576).toFixed(1) + ' MB';
}
