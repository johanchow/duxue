import { api } from '../api';

export async function reportAnswer(thread: string, message: string) {
  const receipt = await api(
    `v1/conversations/${thread}/messages/${message}/report-error`,
    'POST',
    {},
  );
  if (receipt.reported !== true) throw new Error('Missing report receipt');
}
