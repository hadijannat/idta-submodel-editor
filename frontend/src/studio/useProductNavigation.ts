import { useEffect, useRef, useState } from 'react';

/** The product named in the address bar, or an empty string for the product list. */
export const urlId = () => location.hash.replace(/^#product\//, '');

const address = (id: string) => location.pathname + location.search + (id ? '#product/' + id : '');

/**
 * Keeps the open product in step with the address bar.
 *
 * `arrived` runs for Back, Forward and an edited address, in the same update as the
 * new product. Pass a function that keeps its identity between renders.
 */
export function useProductNavigation(arrived: () => void) {
  const [active, setActive] = useState(urlId);
  const visits = useRef(0);
  useEffect(() => {
    const sync = () => {
      visits.current++;
      setActive(urlId());
      arrived();
    };
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, [arrived]);
  return {
    active,
    /**
     * False from a Back or Forward until its hash event arrives. The screen still
     * shows the previous product for that moment.
     */
    settled: () => urlId() === active,
    /** Returns a check that holds until the user moves to another address or product. */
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
