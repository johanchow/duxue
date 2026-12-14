import type { GetServerSideProps } from 'next';
import type { CaptchaConfig } from '../../src/CaptchaButton';
import { resolveCaptchaConfig } from '../../src/lib/captcha-config';
import Home, { getServerSideProps as baseGetServerSideProps } from '../index';

export const getServerSideProps: GetServerSideProps<{
  captcha: CaptchaConfig;
  demoVideoUrl: string;
  initialThreadId: string;
}> = async (ctx) => {
  const raw = ctx.params?.threadId;
  const initialThreadId = typeof raw === 'string' ? raw.trim() : '';
  const base = await baseGetServerSideProps(ctx);
  if ('props' in base) {
    const resolved = await base.props;
    return { props: { ...resolved, initialThreadId } };
  }
  return {
    props: {
      demoVideoUrl: process.env.HOME_DEMO_VIDEO_URL || '',
      captcha: resolveCaptchaConfig(process.env, 'web'),
      initialThreadId,
    },
  };
};

export default Home;
