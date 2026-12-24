import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { Button } from './Button'
import { PasswordField } from './Field'
import { Modal } from './Modal'

describe('PasswordField', () => {
  it('toggles between hidden and visible text without submitting the form', () => {
    const onSubmit = vi.fn((e: React.SubmitEvent) => e.preventDefault())
    function Harness() {
      const [value, setValue] = useState('s3cret-pass')
      return (
        <form onSubmit={onSubmit}>
          <PasswordField
            id="pw"
            label="Password"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </form>
      )
    }
    render(<Harness />)
    const input = screen.getByLabelText(/^password$/i)
    expect(input).toHaveAttribute('type', 'password')

    const toggle = screen.getByRole('button', { name: /show password/i })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(toggle)
    expect(input).toHaveAttribute('type', 'text')
    expect(
      screen.getByRole('button', { name: /hide password/i }),
    ).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(screen.getByRole('button', { name: /hide password/i }))
    expect(input).toHaveAttribute('type', 'password')
    expect(onSubmit).not.toHaveBeenCalled()
  })
})

describe('Button', () => {
  it('shows a spinner, disables itself and is announced busy while loading', () => {
    const onClick = vi.fn()
    render(
      <Button loading loadingText="Saving…" onClick={onClick}>
        Save
      </Button>,
    )
    const button = screen.getByRole('button', { name: /saving/i })
    expect(button).toBeDisabled()
    expect(button).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByTestId('spinner')).toBeInTheDocument()
    fireEvent.click(button)
    expect(onClick).not.toHaveBeenCalled()
  })
})

describe('Modal', () => {
  function renderModal(canClose: boolean) {
    const onClose = vi.fn()
    render(
      <Modal open onClose={onClose} labelledBy="t" canClose={canClose}>
        <h2 id="t">Title</h2>
        <input aria-label="Name" />
      </Modal>,
    )
    return onClose
  }

  it('is a labelled modal dialog that focuses its first field and closes on Escape', () => {
    const onClose = renderModal(true)
    const dialog = screen.getByRole('dialog', { name: 'Title' })
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(screen.getByLabelText('Name')).toHaveFocus()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('cannot be closed while an action is running', () => {
    const onClose = renderModal(false)
    fireEvent.keyDown(document, { key: 'Escape' })
    const close = screen.getByRole('button', { name: /close dialog/i })
    expect(close).toBeDisabled()
    fireEvent.click(close)
    expect(onClose).not.toHaveBeenCalled()
  })
})
