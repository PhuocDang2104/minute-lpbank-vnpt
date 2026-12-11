import { memo } from 'react'
import Markdown from 'react-markdown'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import 'katex/dist/katex.min.css'

export const TutorAnswer = memo(function TutorAnswer({ content }: { content: string }) {
  return <div className="study-answer">
    <Markdown skipHtml remarkPlugins={[remarkMath]} rehypePlugins={[[rehypeKatex, { trust: false, maxSize: 20, maxExpand: 800 }]]}>
      {content}
    </Markdown>
  </div>
})
