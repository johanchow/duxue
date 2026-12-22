import { api } from '../api';

export type Talk = {
  session_id: string;
  preview: string;
  revision: number;
  minutes?: number;
  speech_rate?: number;
  goal?: string | null;
  method?: string | null;
  material?: string | null;
  language?: string | null;
  role?: string | null;
  review_instructions?: string | null;
  voice_available: boolean;
  ai_first: boolean;
  status: string;
  review_status: string;
  review?: string;
  recording?: boolean;
  recording_available?: boolean;
  audio_ready?: boolean;
  audio_duration_sec?: number | null;
};

export type TalkAudio = {
  url: string;
  expires_at: number;
  duration_sec?: number | null;
};

export type TalkReport = {
  session_id: string;
  title: string;
  feedback: string;
  saved: boolean;
};

export function talkApi(thread: string) {
  const base = 'v1/conversations/' + thread + '/live-talk';
  const path = (id: string) => base + '/' + id;
  return {
    prepare: (
      objective: string,
      review: boolean,
      minutes = 15,
      background = '',
      include_context = false,
      speech_rate = 1.0,
      recording = false,
    ): Promise<Talk> =>
      api('v1/agent/turns', 'POST', {
        skill_hint: 'edu.live_talk',
        thread_id: thread,
        content: objective,
        review,
        recording,
        minutes,
        background,
        include_context,
        speech_rate,
        command_id: crypto.randomUUID(),
      }),
    answer: (talk: Talk, answer: string): Promise<Talk> =>
      api(path(talk.session_id) + '/answers', 'POST', {
        revision: talk.revision,
        answer,
      }),
    reports: (): Promise<TalkReport[]> => api(base + '/reports'),
    save: (id: string) => api(path(id) + '/report/save', 'POST'),
    join: (id: string, revision: number) =>
      api(path(id) + '/join', 'POST', { revision }),
    message: (id: string, content: string, message_id: string) =>
      api(path(id) + '/messages', 'POST', { message_id, content }),
    end: (id: string): Promise<Talk> =>
      api(path(id) + '/end', 'POST', undefined, undefined, true),
    retryReview: (id: string): Promise<Talk> =>
      api(path(id) + '/review/retry', 'POST'),
    audio: (id: string): Promise<TalkAudio> => api(path(id) + '/audio'),
    get: (id: string): Promise<Talk> => api(path(id)),
  };
}
