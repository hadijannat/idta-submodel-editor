import clientRelease from './clientRelease.json';

// Projected by build_studio_guides.py from the backend file schemas. There is
// no live policy fetch and imported buyer files cannot supply these limits.
export const buyerContract = clientRelease.buyer;
export const requestSize = buyerContract.requestBytes / 1024 + ' KiB';
export const buyerLanguage = new RegExp(buyerContract.languagePattern);

export function requestBytes(body: string) {
  return new TextEncoder().encode(body).byteLength;
}
