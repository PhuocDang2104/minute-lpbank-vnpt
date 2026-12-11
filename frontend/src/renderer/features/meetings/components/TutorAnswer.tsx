import { memo } from 'react'
import Markdown from 'react-markdown'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import 'katex/dist/katex.min.css'

// Models emit both TeX delimiters and Markdown math, sometimes on the same line.
// Leave literal code examples alone and give display math its own Markdown block.
function mathMarkdown(source: string) {
  const tokens = /(`+)[\s\S]*?\1|^ {0,3}(~{3,})[^\n]*\n[\s\S]*?^ {0,3}\2[ \t]*$|\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)/gm
  return source.replace(tokens, (original, ticks, fence, dollars, brackets, inline) => {
    if (ticks || fence) return original
    if (inline !== undefined) return '$' + inline.trim() + '$'
    return '\n\n$$\n' + (dollars ?? brackets).trim() + '\n$$\n\n'
  })
}

export const TutorAnswer = memo(function TutorAnswer({ content }: { content: string }) {
  return <div className="study-answer">
    <Markdown skipHtml remarkPlugins={[remarkMath]} rehypePlugins={[[rehypeKatex, { trust: false, maxSize: 20, maxExpand: 800 }]]}>
      {mathMarkdown(content)}
    </Markdown>
  </div>
})
