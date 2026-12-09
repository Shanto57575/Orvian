import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import App from '../App'

// Every component source, so buttons inside closed modals are checked too.
const sources = import.meta.glob(['../**/*.tsx', '!../**/*.test.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

/** Opening tags of <button> and <a>, skipping `>` inside {...} expressions. */
function clickableTags(source: string): string[] {
  const tags: string[] = []
  const opener = /<(button|a)(?=[\s>])/g
  let match: RegExpExecArray | null
  while ((match = opener.exec(source)) !== null) {
    let depth = 0
    let i = match.index + match[0].length
    for (; i < source.length; i++) {
      const ch = source[i]
      if (ch === '{') depth++
      else if (ch === '}') depth--
      else if (ch === '>' && depth === 0) break
    }
    tags.push(source.slice(match.index, i + 1))
  }
  return tags
}

describe('clickable elements', () => {
  it('give every <button> and <a> the Tailwind cursor-pointer class', () => {
    const missing: string[] = []
    let checked = 0
    for (const [file, source] of Object.entries(sources)) {
      for (const tag of clickableTags(source)) {
        checked++
        if (!/className=[^>]*\bcursor-pointer\b/.test(tag)) {
          missing.push(`${file}: ${tag.slice(0, 80)}`)
        }
      }
    }
    // Most buttons render through components/ui/Button, whose own <button> is checked here.
    expect(checked).toBeGreaterThan(10)
    expect(missing).toEqual([])
  })

  it('renders buttons in the shell with cursor-pointer', () => {
    const { container } = render(<App />)
    const clickables = container.querySelectorAll('button, a[href]')
    expect(clickables.length).toBeGreaterThan(0)
    for (const element of clickables) {
      expect(element.className).toContain('cursor-pointer')
    }
  })

  it('shows the Orvian logo in the navbar', () => {
    const { container } = render(<App />)
    const header = container.querySelector('header')
    expect(
      header?.querySelector('svg[aria-hidden="true"] circle'),
    ).not.toBeNull()
    expect(header).toHaveTextContent('Orvian')
  })
})
