import type { GetServerSideProps } from 'next';
import type { CaptchaConfig } from '../../src/CaptchaButton';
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
      captcha: {
        prefix: process.env.CAPTCHA_PREFIX || '',
        scene: process.env.CAPTCHA_WEB_SCENE_ID || '',
      },
      initialThreadId,
    },
  };
};

export default Home;
