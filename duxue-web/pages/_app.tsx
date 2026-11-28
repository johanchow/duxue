import type { AppProps } from 'next/app';
import Head from 'next/head';
import '../src/style.css';
import 'katex/dist/katex.min.css';
export default function App({ Component, pageProps }: AppProps) {
  return (
    <>
      <Head>
        <title>读学 · 教师工作台</title>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>
      <Component {...pageProps} />
    </>
  );
}
