import type { TestingLibraryMatchers } from '@testing-library/jest-dom/matchers'

declare module 'vitest' {
  // Vitest 5 added a return-type parameter `R` to `Assertion<R, T>`, whereas
  // @testing-library/jest-dom@6.6 still augments the 1-param v2/v3 shape.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any, @typescript-eslint/no-empty-object-type
  interface Assertion<R = void, T = any> extends TestingLibraryMatchers<R, T> {}
}
