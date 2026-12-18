// SPDX-License-Identifier: MPL-2.0
/** A module that starts a timer, asks for a frame and listens, as soon as it is imported. */
const nothing = () => undefined;
setTimeout(nothing, 1000);
requestAnimationFrame(nothing);
addEventListener('message', nothing);
export const started = true;
