import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { MotionGlobalConfig } from 'motion/react';
import { afterEach, beforeEach, expect } from 'vitest';
import { mockApi, unexpected } from './api';

// Pages switch at once: an animated switch keeps the old page on screen while it fades out.
MotionGlobalConfig.skipAnimations = true;

// No test reaches a backend: a request the test didn't expect fails it.
beforeEach(() => {
  unexpected.length = 0;
  mockApi();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  expect(unexpected, 'requests no route answered').toEqual([]);
});
