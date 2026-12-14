import type { MouseEventHandler } from 'react';

// WebKit can leave the prior field focused on a pointer click. Make the
// invoking button the return target before Modal captures activeElement.
export function dialogTrigger(open: () => void): MouseEventHandler<HTMLButtonElement> {
  return (event) => {
    event.currentTarget.focus({ preventScroll: true });
    open();
  };
}
