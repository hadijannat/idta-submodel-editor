import { useEffect, useRef, useState, type MouseEventHandler, type ReactNode } from 'react';
import { Icon, type IconName } from '../shared/Icon';
import { useText } from './locale';

export { Icon };
export type { IconName };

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
        // Dismissing a native file picker also bubbles a cancel event.
        if (e.target !== e.currentTarget) return;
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
