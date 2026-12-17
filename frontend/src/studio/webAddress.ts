// Check the authority as written before URL parsing can turn e.g. http:///file
// into a different address. Keep the supplier's exact string and never fetch it.
function webAddress(value: string) {
  const match = /^https?:\/\/([^/?#]+)/i.exec(value);
  if (!match) return;
  const authority = match[1];
  if (authority.includes('@') || authority.endsWith(':') || /[\s\\\x7f]/.test(value)) return;
  for (const char of value) if (char.charCodeAt(0) < 32) return;
  try {
    const url = new URL(value);
    if (!url.hostname || url.port === '0') return;
    return { protocol: url.protocol, suffix: value.slice(match[0].length) };
  } catch {
    return;
  }
}

export function isWebAddress(value: string) {
  return !!webAddress(value);
}

// An AAS product identifier is an xs:anyURI. Test its spelling before the
// browser can escape raw characters. The full model review stays on the server.
export function isProductLink(value: string) {
  const address = webAddress(value);
  if (address?.protocol !== 'https:') return false;
  const { suffix } = address;
  return (
    !/[^\x21-\x7e]|[<>"`{}|^]|%(?![\da-f]{2})/i.test(value) &&
    !suffix.includes('[') &&
    !suffix.includes(']') &&
    suffix.indexOf('#') === suffix.lastIndexOf('#')
  );
}
