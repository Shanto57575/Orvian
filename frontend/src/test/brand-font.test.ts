/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import mainSource from '../main.tsx?raw'

// Vitest stubs CSS imports (even ?raw), so read the stylesheet from disk.
// Vitest runs from the frontend/ root (where vite.config.ts lives).
const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf-8')

describe('brand font', () => {
  it('makes Plus Jakarta Sans the Tailwind font-sans token, not just the body font', () => {
    // App.tsx uses the font-sans utility, which would otherwise reset to the system stack.
    expect(css).toMatch(/--font-sans:\s*'Plus Jakarta Sans Variable'/)
    expect(css).toMatch(/font-family:\s*var\(--font-sans\)/)
  })

  it('bundles the self-hosted font files', () => {
    expect(mainSource).toContain(
      "import '@fontsource-variable/plus-jakarta-sans'",
    )
  })
})
