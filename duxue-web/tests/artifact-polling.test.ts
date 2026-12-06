import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  MAX_TRANSIENT_POLL_RETRIES,
  isTransientPollError,
  nextTransientRetryDelayMs,
  shouldRetryCoursewarePoll,
} from '../src/features/artifact/hooks/pollingPolicy.ts';

function httpError(status: number, message = '操作失败，请重试') {
  return Object.assign(new Error(message), { status });
}

test('transient network, 5xx, and 429 errors are retryable while 4xx errors are not', () => {
  assert.equal(isTransientPollError(new TypeError('Failed to fetch')), true);
  assert.equal(isTransientPollError(httpError(500)), true);
  assert.equal(isTransientPollError(httpError(502)), true);
  assert.equal(isTransientPollError(httpError(503)), true);
  assert.equal(isTransientPollError(httpError(429)), true);

  assert.equal(isTransientPollError(httpError(400)), false);
  assert.equal(isTransientPollError(httpError(401)), false);
  assert.equal(isTransientPollError(httpError(403)), false);
  assert.equal(isTransientPollError(httpError(404)), false);
  assert.equal(isTransientPollError(httpError(409)), false);
  assert.equal(isTransientPollError(httpError(422)), false);
});

test('in-flight courseware polling retries transient blips up to cap then stops', () => {
  for (let i = 0; i < MAX_TRANSIENT_POLL_RETRIES; i++) {
    assert.equal(
      shouldRetryCoursewarePoll({
        isCourseware: true,
        wasInFlight: true,
        hasLoaded: true,
        consecutiveFailures: i,
        error: httpError(500),
      }),
      true,
    );
  }
  assert.equal(
    shouldRetryCoursewarePoll({
      isCourseware: true,
      wasInFlight: true,
      hasLoaded: true,
      consecutiveFailures: MAX_TRANSIENT_POLL_RETRIES,
      error: httpError(500),
    }),
    false,
  );
  assert.equal(
    shouldRetryCoursewarePoll({
      isCourseware: true,
      wasInFlight: true,
      hasLoaded: true,
      consecutiveFailures: 0,
      error: httpError(404),
    }),
    false,
  );
  assert.equal(
    shouldRetryCoursewarePoll({
      isCourseware: true,
      wasInFlight: false,
      hasLoaded: true,
      consecutiveFailures: 0,
      error: httpError(500),
    }),
    false,
  );
  assert.equal(
    shouldRetryCoursewarePoll({
      isCourseware: false,
      wasInFlight: true,
      hasLoaded: false,
      consecutiveFailures: 0,
      error: httpError(500),
    }),
    false,
  );
});

test('backoff delays increase monotonically and stay bounded', () => {
  const delays = [1, 2, 3, 4, 5, 6].map((n) => nextTransientRetryDelayMs(n));
  assert.deepEqual(delays, [1500, 2500, 4000, 6000, 8000, 8000]);
});
