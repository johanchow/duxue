import type { AppProps } from 'next/app';
import Head from 'next/head';
import { I18nProvider } from '../src/i18n';
import '../src/style.css';
import '../src/home.css';
import 'katex/dist/katex.min.css';
export default function App({ Component, pageProps }: AppProps) {
  return (
    <I18nProvider>
      <Head>
        <title>知芽工作台 · 教师与家长的 AI 教育工作台</title>
        <meta
          name="description"
          content="面向教师、伴学师与家长的 AI 教育工作台：整页作业批改诊断、动态互动课件、备课教案与自验变式出题，与知芽 App 学生端启发伴学无缝协同。"
        />
        <link rel="icon" href="/_next/image?url=%2Fimages%2Fzhiya-logo.png&w=64&q=75" sizes="64x64" />
        <link rel="apple-touch-icon" href="/images/zhiya-logo.png" />
        <meta name="application-name" content="知芽" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>
      <Component {...pageProps} />
    </I18nProvider>
  );
}
