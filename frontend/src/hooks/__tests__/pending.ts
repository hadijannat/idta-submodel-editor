// SPDX-License-Identifier: MPL-2.0
// The Promise constructor installs both callbacks synchronously.
export function pending<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((success, failure) => {
    resolve = success;
    reject = failure;
  });
  return { promise, resolve, reject };
}
