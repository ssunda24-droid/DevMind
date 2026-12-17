import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// Shows the AI's Markdown (bold, lists, code, tables) as formatted text.
// react-markdown never runs raw HTML from the text, and it blocks unsafe
// links such as "javascript:", so a reply quoting a malicious file is safe.
// Images are not loaded: the browser would fetch them without a click, so a
// file the AI read could make it send chat text to another site in an image URL.
function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          // Links open in a new tab so the chat stays open.
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ),
          img: ({ alt }) => <span>[image{alt ? `: ${alt}` : ""}]</span>,
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

// memo: React re-draws the whole chat for every streamed piece, but earlier
// replies don't change, so reuse their formatted result instead of formatting
// them again (about 10 ms each for a long reply).
export default memo(Markdown);
