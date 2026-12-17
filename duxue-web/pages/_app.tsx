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
        <title>知芽 · K–12 AI 伴学答疑、智能备课与批改</title>
        <meta
          name="description"
          content="知芽为孩子提供启发式答疑，帮助老师制作互动课件、批改作业，让家长通过学习晚报了解孩子的思考过程。"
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
