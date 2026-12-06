import type { AppProps } from 'next/app';
import Head from 'next/head';
import '../src/style.css';
import '../src/home.css';
import 'katex/dist/katex.min.css';
export default function App({ Component, pageProps }: AppProps) {
  return (
    <>
      <Head>
        <title>读学工作台 · 教师与家长的 AI 教育工作台</title>
        <meta
          name="description"
          content="面向教师、伴学师与家长的 AI 教育工作台：整页作业批改诊断、动态互动课件、备课教案与自验变式出题，与读学 App 学生端启发伴学无缝协同。"
        />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>
      <Component {...pageProps} />
    </>
  );
}
