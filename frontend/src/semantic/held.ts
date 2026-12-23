// SPDX-License-Identifier: MPL-2.0
/** The one sign-in for licensed dictionaries. It lives in the memory of this page only. */
import type { Session } from '../shared/signIn';

let held: Session | null = null;
/** The last sign-in ended by itself, so the person has to be told. */
let over = false;
let timer: ReturnType<typeof setTimeout> | undefined;
const watching = new Set<() => void>();
/** A browser fires a longer timer at once, so a long wait is made in steps. */
const LONGEST = 2 ** 31 - 1;

function wait(session: Session) {
  const left = Math.max(0, session.until - Date.now());
  timer = setTimeout(
    () => (left > LONGEST ? wait(session) : keep(null, true)),
    Math.min(left, LONGEST)
  );
}
export function keep(session: Session | null, ended = false) {
  clearTimeout(timer);
  held = session;
  over = ended;
  if (session) wait(session);
  watching.forEach((tell) => tell());
}
export const current = () => held;
export const ended = () => over;
export const subscribe = (tell: () => void) => {
  watching.add(tell);
  return () => void watching.delete(tell);
};
/** The server refused this token. A late answer must not sign out the next person. */
export function refuse(token: string) {
  if (held?.token === token) keep(null, true);
}
