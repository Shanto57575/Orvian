import { Suspense, lazy } from 'react'
import type { AnswerMarkdownProps } from './AnswerMarkdown'

function PlainAnswer({ text }: AnswerMarkdownProps) {
  return (
    <p className="text-[15px] leading-relaxed break-words whitespace-pre-wrap text-ink">
      {text}
    </p>
  )
}

const loadMarkdown = () =>
  import('./AnswerMarkdown')
    .then((module) => ({ default: module.AnswerMarkdown }))
    // E.g. a tab left open across a deploy: the text is still readable unformatted.
    .catch(() => ({ default: PlainAnswer }))

const Markdown = lazy(loadMarkdown)

/**
 * The Markdown renderer is a third of the app's code and not needed until the first answer,
 * so it loads after the page. `preloadMarkdown` fetches it before it is needed.
 */
export function AnswerMarkdown(props: AnswerMarkdownProps) {
  return (
    <Suspense fallback={<PlainAnswer {...props} />}>
      <Markdown {...props} />
    </Suspense>
  )
}
