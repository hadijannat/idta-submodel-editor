// SPDX-License-Identifier: MPL-2.0
import { useEffect, useEffectEvent, useRef, useState } from 'react';

/** The product named in the address bar, or an empty string for the product list. */
export const urlId = () => location.hash.replace(/^#product\//, '');

const address = (id: string) => location.pathname + location.search + (id ? '#product/' + id : '');

/**
 * Keeps the open product in step with the address bar.
 *
 * `arrived` runs for Back, Forward and an edited address, in the same update as the
 * new product.
 */
export function useProductNavigation(arrived: () => void) {
  const [active, setActive] = useState(urlId);
  const visits = useRef(0);
  const sync = useEffectEvent(() => {
    visits.current++;
    setActive(urlId());
    arrived();
  });
  useEffect(() => {
    // One listener for the life of the page, whatever function the caller passes.
    const listen = () => sync();
    window.addEventListener('hashchange', listen);
    return () => window.removeEventListener('hashchange', listen);
  }, []);
  return {
    active,
    /**
     * False from a Back or Forward until its hash event arrives. The screen still
     * shows the previous product for that moment.
     */
    settled: () => urlId() === active,
    /**
     * Returns a check that holds until the next visit: Back, Forward, an edited address
     * or `show`, even one for the product that is already open.
     */
    mark() {
      const visit = visits.current;
      return () => visit === visits.current && urlId() === active;
    },
    /** Opens a product, or the product list for an empty ID, and records it in history. */
    show(id: string) {
      visits.current++;
      if (urlId() !== id) history.pushState(null, '', address(id));
      setActive(id);
    },
    /** Replaces the address of a product that no longer exists with the product list. */
    leave(id: string) {
      if (urlId() !== id) return;
      history.replaceState(null, '', address(''));
      setActive('');
    },
  };
}
