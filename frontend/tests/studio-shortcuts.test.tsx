// SPDX-License-Identifier: MPL-2.0
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import ProductShortcuts from '../src/studio/ProductShortcuts';
import { Language, type Locale } from '../src/shared/locale';

afterEach(cleanup);

function product(locale: Locale = 'en') {
  const submitted = vi.fn();
  const review = vi.fn();
  const buyer = vi.fn();
  render(
    <Language.Provider value={locale}>
      <button id="studio-review" onClick={review}>
        Review
      </button>
      <form onSubmit={submitted}>
        <h1 id="studio-heading" tabIndex={-1}>
          Controller
        </h1>
        <ProductShortcuts />
        <input aria-label="Serial number" />
      </form>
      <button id="studio-buyer" onClick={buyer}>
        Buyer
      </button>
    </Language.Provider>
  );
  for (const control of document.querySelectorAll('button,h1')) control.scrollIntoView = vi.fn();
  const heading = screen.getByRole('heading');
  heading.focus();
  return { submitted, review, buyer, heading, user: userEvent.setup() };
}

it('moves from the product heading to review without reviewing or changing the route', async () => {
  const { user, submitted, review } = product();
  const previous = location.href;
  await user.tab();
  expect(screen.getByRole('button', { name: 'Go to package review' })).toHaveFocus();
  await user.keyboard('{Enter}');
  expect(screen.getByRole('button', { name: 'Review' })).toHaveFocus();
  expect(submitted).not.toHaveBeenCalled();
  expect(review).not.toHaveBeenCalled();
  expect(location.href).toBe(previous);
  await user.keyboard('{Enter}');
  expect(review).toHaveBeenCalledOnce();
});

it('keeps the second shortcut reachable in German and preserves field order', async () => {
  const { user, submitted, buyer, heading } = product('de');
  await user.tab();
  await user.tab();
  const shortcut = screen.getByRole('button', { name: 'Zu den Kundenanforderungen' });
  expect(shortcut).toHaveFocus();
  await user.tab();
  expect(screen.getByLabelText('Serial number')).toHaveFocus();
  await user.tab({ shift: true });
  await user.keyboard('{Escape}');
  expect(heading).toHaveFocus();
  await user.tab();
  expect(screen.getByRole('button', { name: 'Zur Paketprüfung' })).toHaveFocus();
  await user.tab();
  await user.keyboard('{Enter}');
  expect(screen.getByRole('button', { name: 'Buyer' })).toHaveFocus();
  expect(buyer).not.toHaveBeenCalled();
  expect(submitted).not.toHaveBeenCalled();
});

it('leaves focus in place if the requested action becomes unavailable', () => {
  product();
  const shortcut = screen.getByRole('button', { name: 'Go to package review' });
  shortcut.focus();
  screen.getByRole('button', { name: 'Review' }).setAttribute('disabled', '');
  fireEvent.click(shortcut);
  expect(shortcut).toHaveFocus();
});
