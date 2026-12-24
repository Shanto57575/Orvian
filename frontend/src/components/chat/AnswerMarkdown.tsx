import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { cn } from '../../lib/utils'

// Optional backticks: a tag a model wrapped in code formatting is still a citation.
const CITATION_TAG = /`?\[(DOC-[A-Z0-9-]+#C\d{2,3})\]`?/g
const CITE_HREF = '#cite-'

/**
 * Replace verified citation tags with numbered links (rendered as small buttons) and drop any
 * tag that is not in the verified list, e.g. while an answer is still streaming.
 */
function numberCitations(text: string, citationIds: string[]): string {
  return text.replace(CITATION_TAG, (_tag, id: string) => {
    const index = citationIds.indexOf(id)
    return index === -1
      ? ''
      : `[${index + 1}](${CITE_HREF}${encodeURIComponent(id)})`
  })
}

export interface AnswerMarkdownProps {
  text: string
  citationIds?: string[]
  onCitation?: (citationId: string) => void
  className?: string
}

/**
 * The model's answer as formatted text. Raw HTML and images are never rendered: answers are
 * model output and may echo untrusted data, and an image URL could leak data when loaded.
 */
export function AnswerMarkdown({
  text,
  citationIds = [],
  onCitation,
  className,
}: AnswerMarkdownProps) {
  const components: Components = {
    p: ({ children }) => (
      <p className="my-2 first:mt-0 last:mb-0">{children}</p>
    ),
    ul: ({ children }) => (
      <ul className="my-2 list-disc space-y-1 pl-5 marker:text-ink-faint">
        {children}
      </ul>
    ),
    ol: ({ children }) => (
      <ol className="my-2 list-decimal space-y-1 pl-5 marker:text-ink-faint">
        {children}
      </ol>
    ),
    li: ({ children }) => <li className="pl-0.5">{children}</li>,
    strong: ({ children }) => (
      <strong className="font-semibold text-ink">{children}</strong>
    ),
    // Answers should not have headings; if a model adds one, keep it modest.
    h1: ({ children }) => <p className="mt-3 mb-1 font-semibold">{children}</p>,
    h2: ({ children }) => <p className="mt-3 mb-1 font-semibold">{children}</p>,
    h3: ({ children }) => <p className="mt-3 mb-1 font-semibold">{children}</p>,
    h4: ({ children }) => <p className="mt-3 mb-1 font-semibold">{children}</p>,
    blockquote: ({ children }) => (
      <blockquote className="my-2 border-l-2 border-line-strong pl-3 text-ink-soft">
        {children}
      </blockquote>
    ),
    code: ({ children }) => (
      <code className="rounded bg-sand px-1 py-0.5 text-[0.92em]">
        {children}
      </code>
    ),
    pre: ({ children }) => (
      <pre className="my-2 overflow-x-auto rounded-lg bg-sand p-3 text-[13px]">
        {children}
      </pre>
    ),
    hr: () => <hr className="my-3 border-line" />,
    table: ({ children }) => (
      <div className="my-3 overflow-x-auto rounded-lg border border-line">
        <table className="w-full border-collapse text-[13px]">{children}</table>
      </div>
    ),
    thead: ({ children }) => <thead className="bg-sand/60">{children}</thead>,
    th: ({ children, style }) => (
      <th
        style={style}
        className="border-b border-line px-3 py-2 text-left font-semibold whitespace-nowrap text-ink-soft"
      >
        {children}
      </th>
    ),
    td: ({ children, style }) => (
      <td
        style={style}
        className="border-b border-line/70 px-3 py-2 align-top tabular-nums"
      >
        {children}
      </td>
    ),
    a: ({ href, children }) => {
      if (href?.startsWith(CITE_HREF)) {
        const id = decodeURIComponent(href.slice(CITE_HREF.length))
        return (
          <button
            type="button"
            onClick={() => onCitation?.(id)}
            aria-label={`Show policy source ${String(children)}`}
            className="mx-0.5 inline-flex h-[18px] min-w-[18px] -translate-y-px cursor-pointer items-center justify-center rounded-full bg-brand-100 px-1 align-middle text-[11px] font-semibold text-brand-800 transition-colors hover:bg-brand-200"
          >
            {children}
          </button>
        )
      }
      return (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer nofollow"
          className="cursor-pointer font-medium text-brand-700 underline underline-offset-2 hover:text-brand-800"
        >
          {children}
        </a>
      )
    },
  }

  return (
    <div
      className={cn(
        'text-[15px] leading-relaxed break-words text-ink',
        className,
      )}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={components}
        skipHtml
        disallowedElements={['img']}
      >
        {numberCitations(text, citationIds)}
      </ReactMarkdown>
    </div>
  )
}
