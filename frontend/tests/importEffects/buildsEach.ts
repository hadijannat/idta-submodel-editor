// SPDX-License-Identifier: MPL-2.0
/** A module that builds each browser object that loads or sends something, as soon as it is imported. */
export const built = [
  new XMLHttpRequest(),
  new WebSocket('wss://studio.invalid/'),
  new EventSource('/api/studio/events'),
  new WebTransport('https://studio.invalid/'),
  new RTCPeerConnection(),
  new BroadcastChannel('studio'),
  new Worker('/studio-worker.js'),
  new SharedWorker('/studio-worker.js'),
  new Image(),
];
