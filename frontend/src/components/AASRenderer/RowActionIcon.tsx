const strokes = {
  up: 'M8 13V3 M3 8l5-5 5 5',
  down: 'M8 3v10 M3 8l5 5 5-5',
  remove: 'M3.5 3.5l9 9 M12.5 3.5l-9 9',
};

/** The owning button supplies the accessible name and disabled state. */
export function RowActionIcon({ action }: { action: keyof typeof strokes }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={strokes[action]} />
    </svg>
  );
}
