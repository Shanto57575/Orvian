import { useState, type ComponentPropsWithRef, type ReactNode } from 'react'
import { Eye, EyeOff, Lock } from 'lucide-react'
import { cn } from '../../lib/utils'

const INPUT =
  'h-11 w-full rounded-xl border border-line-strong bg-surface text-[15px] text-ink transition-colors placeholder:text-ink-faint/80 hover:border-brand-400 focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-500/15 disabled:cursor-not-allowed disabled:bg-sand/60 disabled:opacity-70 sm:text-sm'

interface FieldShellProps {
  id: string
  label: string
  /** Shown to the right of the label, e.g. a "Forgot password?" link. */
  labelAction?: ReactNode
  hint?: ReactNode
  children: ReactNode
}

function FieldShell({
  id,
  label,
  labelAction,
  hint,
  children,
}: FieldShellProps) {
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between gap-3">
        <label htmlFor={id} className="text-[13px] font-semibold text-ink-soft">
          {label}
        </label>
        {labelAction}
      </div>
      {children}
      {hint && (
        <p id={`${id}-hint`} className="mt-1.5 text-xs text-ink-faint">
          {hint}
        </p>
      )}
    </div>
  )
}

interface TextFieldProps extends Omit<ComponentPropsWithRef<'input'>, 'id'> {
  id: string
  label: string
  icon?: ReactNode
  labelAction?: ReactNode
  hint?: ReactNode
}

export function TextField({
  id,
  label,
  icon,
  labelAction,
  hint,
  className,
  ...input
}: TextFieldProps) {
  return (
    <FieldShell id={id} label={label} labelAction={labelAction} hint={hint}>
      <div className="relative">
        {icon && (
          <span className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-ink-faint [&>svg]:h-4 [&>svg]:w-4">
            {icon}
          </span>
        )}
        <input
          id={id}
          aria-describedby={hint ? `${id}-hint` : undefined}
          className={cn(INPUT, icon ? 'pl-10' : 'pl-3.5', 'pr-3.5', className)}
          {...input}
        />
      </div>
    </FieldShell>
  )
}

interface SelectFieldProps extends Omit<ComponentPropsWithRef<'select'>, 'id'> {
  id: string
  label: string
}

export function SelectField({
  id,
  label,
  className,
  ...select
}: SelectFieldProps) {
  return (
    <FieldShell id={id} label={label}>
      <select
        id={id}
        className={cn(INPUT, 'cursor-pointer px-3', className)}
        {...select}
      />
    </FieldShell>
  )
}

type PasswordFieldProps = Omit<TextFieldProps, 'type' | 'icon'>

/** Password input with a show/hide toggle. The toggle never submits the form. */
export function PasswordField({
  id,
  label,
  labelAction,
  hint,
  className,
  disabled,
  ...input
}: PasswordFieldProps) {
  const [visible, setVisible] = useState(false)
  return (
    <FieldShell id={id} label={label} labelAction={labelAction} hint={hint}>
      <div className="relative">
        <Lock
          aria-hidden
          className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-ink-faint"
        />
        <input
          id={id}
          type={visible ? 'text' : 'password'}
          disabled={disabled}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          aria-describedby={hint ? `${id}-hint` : undefined}
          className={cn(INPUT, 'pr-12 pl-10', className)}
          {...input}
        />
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          disabled={disabled}
          aria-label={visible ? 'Hide password' : 'Show password'}
          aria-pressed={visible}
          aria-controls={id}
          className="cursor-pointer absolute top-1/2 right-1.5 flex h-8 w-9 -translate-y-1/2 items-center justify-center rounded-lg text-ink-faint transition-colors hover:bg-sand hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
        >
          {visible ? (
            <EyeOff className="h-4 w-4" aria-hidden />
          ) : (
            <Eye className="h-4 w-4" aria-hidden />
          )}
        </button>
      </div>
    </FieldShell>
  )
}
