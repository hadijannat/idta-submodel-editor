import { useEffect, useRef, useState, type MouseEventHandler, type ReactNode } from 'react';
import { useText } from './locale';

const icons = {
  plus: 'M12 5v14M5 12h14',
  arrow: 'M4 12h16m-7-7 7 7-7 7',
  back: 'M20 12H4m7-7-7 7 7 7',
  down: 'm6 9 6 6 6-6',
  right: 'm9 6 6 6-6 6',
  up: 'm6 15 6-6 6 6',
  check: 'm4 12 5 5L20 6',
  close: 'm6 6 12 12M6 18 18 6',
  upload: 'M4 17v3h16v-3M12 4v12M6 10l6-6 6 6',
  download: 'M4 17v3h16v-3M12 4v11m-5-5 5 5 5-5',
  folder: 'M3 19V5h7l2 3h7v3M3 19l3-8h16l-3 8Z',
  search: 'M20 20l-5-5M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z',
  table: 'M3 4h18v16H3zM3 9h18M3 14h18M9 9v11',
  file: 'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h5',
  cube: 'm12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5',
  layers: 'm12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5',
  copy: 'M9 9h12v12H9zM15 5V3H3v12h2',
  clock: 'M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
  info: 'M12 11v5m0-9v.4M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
  undo: 'M3 9h11a6 6 0 0 1 0 12h-2M3 9l5-5M3 9l5 5',
  redo: 'M21 9H10a6 6 0 0 0 0 12h2M21 9l-5-5M21 9l-5 5',
  code: 'm7 7-5 5 5 5M17 7l5 5-5 5M14 4l-4 16',
  list: 'M8 6h13M8 12h13M8 18h13M3 6h.7M3 12h.7M3 18h.7',
  image: 'M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M16 8h.1',
  shield: 'M12 2 3 6v6q1 7 9 10 8-3 9-10V6zM8 12l3 3 5-6',
  alert: 'M12 8v5m0 3v.2M12 3 2 20h20Z',
  delete: 'M4 6h16M9 6V3h6v3m3 0-1 15H7L6 6m4 5v6m4-6v6',
  edit: 'M4 20l1-5L17 3l4 4L9 19zM14 6l4 4',
  history: 'M3 5v6h6M3 11a9 9 0 1 1 2 7M12 7v5l3 2',
  filters: 'M3 6h5m4 0h9M3 12h10m4 0h4M3 18h3m4 0h11M8 4h4v4H8zM13 10h4v4h-4zM6 16h4v4H6z',
  globe: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM3 12h18M12 3q-8 9 0 18 8-9 0-18Z',
  link: 'M10 14l4-4M7 10l-3 3a5 5 0 0 0 7 7l3-3M10 7l3-3a5 5 0 1 1 7 7l-3 3',
  external: 'M14 4h6v6M20 4l-9 9M9 5H4v15h15v-5',
  refresh: 'M20 4v6h-6M4 20v-6h6M19 10a8 8 0 0 0-14-3M5 14a8 8 0 0 0 14 3',
  print: 'M6 9V3h12v6M6 17H3V9h18v8h-3M6 14h12v7H6zM17 12h.5',
  home: 'M3 10l9-7 9 7v10h-6v-7H9v7H3z',
  inbox: 'M3 14l3-10h12l3 10v6H3zM3 14h5l2 3h4l2-3h5',
  more: 'M5 12h.1m6.9 0h.1m6.9 0h.1',
  locate: 'M12 2v4m0 12v4M2 12h4m12 0h4M19 12a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z',
  help: 'M9 9a3 3 0 1 1 5 2l-2 2v1m0 3v.1M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3',
};
export type IconName = keyof typeof icons;
export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      className="icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={name === 'more' ? 4 : 1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={icons[name]} />
    </svg>
  );
}

export function Control({
  title,
  icon,
  onClick,
  disabled = false,
  children,
}: {
  title: string;
  icon: IconName;
  onClick: MouseEventHandler<HTMLButtonElement>;
  disabled?: boolean;
  children?: ReactNode;
}) {
  return (
    <button
      type="button"
      className={'button subtle ' + (!children ? 'square' : '')}
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-label={title}
    >
      <Icon name={icon} />
      {children}
    </button>
  );
}
export function Feedback({
  id,
  message,
  kind = 'error',
}: {
  id?: string;
  message: string;
  kind?: 'error' | 'ok' | 'hint';
}) {
  return message ? (
    <div id={id} className={'feedback ' + kind} role={kind === 'error' ? 'alert' : 'status'}>
      <Icon name={kind === 'error' ? 'alert' : kind === 'ok' ? 'check' : 'info'} size={17} />
      <span>{message}</span>
    </div>
  ) : null;
}
export function Modal({
  title,
  children,
  onClose,
  wide = false,
  eyebrow,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
  eyebrow?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const t = useText();
  useEffect(() => {
    const el = ref.current!;
    const opener = document.activeElement;
    el.showModal();
    const old = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      el.close();
      document.body.style.overflow = old;
      if (opener instanceof HTMLElement && opener.isConnected && opener !== document.body)
        opener.focus({ preventScroll: true });
      // Deleting a row or adding the last template can remove the invoking button.
      if (document.activeElement === document.body)
        document.getElementById('studio-heading')?.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      className={'modal' + (wide ? ' wide' : '')}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) {
          const r = ref.current.getBoundingClientRect();
          if (
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom
          )
            onClose();
        }
      }}
    >
      <header className="dialogHead">
        <div>
          {eyebrow && <div className="overline">{eyebrow}</div>}
          <h2>{title}</h2>
        </div>
        <Control icon="close" title={t('Close', 'Schließen')} onClick={onClose} />
      </header>
      <div className="dialogBody">{children}</div>
    </dialog>
  );
}
export function FilePicker({
  id,
  errorId,
  accept,
  label,
  onFiles,
  multiple = false,
  icon = 'upload',
  className = 'button light',
  disabled = false,
}: {
  id?: string;
  errorId?: string;
  accept: string;
  label: string;
  onFiles: (files: File[]) => void;
  multiple?: boolean;
  icon?: IconName;
  className?: string;
  disabled?: boolean;
}) {
  const ref = useRef<HTMLInputElement>(null);
  return (
    <>
      <button
        type="button"
        id={id}
        aria-invalid={errorId ? true : undefined}
        aria-describedby={errorId}
        className={className}
        disabled={disabled}
        onClick={() => ref.current?.click()}
      >
        <Icon name={icon} size={17} />
        {label}
      </button>
      <input
        ref={ref}
        type="file"
        aria-invalid={errorId ? true : undefined}
        aria-describedby={errorId}
        hidden
        disabled={disabled}
        tabIndex={-1}
        aria-label={label}
        accept={accept}
        multiple={multiple}
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = '';
          if (files.length) onFiles(files);
        }}
      />
    </>
  );
}
export function Drop({
  onFiles,
  children,
  multiple = false,
}: {
  onFiles: (files: File[]) => void;
  children: ReactNode;
  multiple?: boolean;
}) {
  const [drag, setDrag] = useState(false);
  const t = useText();
  const [error, setError] = useState('');
  return (
    <div
      className={'drop ' + (drag ? 'dragging' : '')}
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        const files = Array.from(e.dataTransfer.files);
        if (!multiple && files.length > 1) {
          setError(t('Choose one file at a time.', 'Bitte nur eine Datei auswählen.'));
          return;
        }
        if (files.length) {
          setError('');
          onFiles(files);
        }
      }}
    >
      {children}
      <Feedback message={error} />
    </div>
  );
}
export function Loading({ label }: { label: string }) {
  return (
    <div className="busy" role="status">
      <span className="spinner" />
      {label}
    </div>
  );
}

// Large batch reviews only need the row a user has chosen to inspect.
export function DelayedDetails({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="changes" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>{title}</summary>
      {open && children}
    </details>
  );
}
