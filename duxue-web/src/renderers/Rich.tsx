import remarkGfm from 'remark-gfm';
import 'katex/contrib/mhchem';
import Markdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
export function Rich({ text }: { text?: string }) {
  const markdown = (text || '')
    .replace(/\\\[([\s\S]*?)\\\]/g, (_, value) => '\n$$\n' + value + '\n$$\n')
    .replace(/\\\(([\s\S]*?)\\\)/g, (_, value) => '$' + value + '$');
  return (
    <div className="rich">
      <Markdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeKatex, { trust: false }]]}
        components={{
          img: ({ alt }) => <span>{alt}</span>,
          a: ({ children }) => <span>{children}</span>,
        }}
      >
        {markdown}
      </Markdown>
    </div>
  );
}
