// Flat ESLint config (eslint v9+): TypeScript, React and its hooks rules, with
// Prettier interop. It holds the rules that catch real bugs, not house style.

import js from '@eslint/js';
import globals from 'globals';
import tsPlugin from '@typescript-eslint/eslint-plugin';
import tsParser from '@typescript-eslint/parser';
import reactPlugin from 'eslint-plugin-react';
import reactHooks from 'eslint-plugin-react-hooks';
import prettier from 'eslint-config-prettier';

export default [
  {
    // Files we never lint — generated output and configs.
    ignores: [
      'dist/**',
      'node_modules/**',
      'e2e/**',
      'vite.config.ts',
      'vitest.config.ts',
      'eslint.config.js',
      '.prettierrc.json',
      'public/**',
    ],
  },
  js.configs.recommended,
  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: {
      parser: tsParser,
      parserOptions: {
        ecmaVersion: 'latest',
        sourceType: 'module',
        ecmaFeatures: { jsx: true },
      },
      globals: {
        ...globals.browser,
        ...globals.es2024,
      },
    },
    plugins: {
      '@typescript-eslint': tsPlugin,
      react: reactPlugin,
      'react-hooks': reactHooks,
    },
    settings: {
      react: { version: 'detect' },
    },
    rules: {
      // TypeScript essentials only: the full recommended set reports hundreds
      // of style diagnostics; these are the rules that catch real bugs.
      '@typescript-eslint/no-unused-vars': [
        'warn',
        { argsIgnorePattern: '^_', varsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_' },
      ],
      '@typescript-eslint/no-explicit-any': 'off',
      'no-unused-vars': 'off', // superseded by @typescript-eslint version
      'no-empty': ['warn', { allowEmptyCatch: true }],
      'no-undef': 'off', // TS handles this; ESLint flags valid global types

      'no-restricted-imports': ['error', {
        paths: [{
          name: 'react-i18next',
          importNames: ['Trans'],
          message: 'Trans brings an HTML parser into the start-up chunk; split the translated text instead.',
        }],
      }],

      // React
      'react/jsx-uses-react': 'off',
      'react/react-in-jsx-scope': 'off',
      'react/prop-types': 'off',
      'react/no-unescaped-entities': 'off',

      // React Hooks
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
    },
  },
  {
    // Build and lint scripts run under Node, not in the browser.
    files: ['scripts/**/*.mjs'],
    languageOptions: {
      globals: {
        ...globals.node,
      },
    },
  },
  {
    // These modules were moved onto the typed API client; a raw fetch would
    // bypass its shared headers, base URL and ApiError handling again.
    files: [
      'src/collab/**/*.{ts,tsx}',
      'src/components/panels/**/*.{ts,tsx}',
      'src/hooks/data/useObjectInfo.ts',
      'src/hooks/workflow/useWorkflow.ts',
    ],
    rules: {
      'no-restricted-syntax': [
        'error',
        {
          selector: "CallExpression[callee.type='Identifier'][callee.name='fetch']",
          message: 'Use the API client in src/api/client.ts instead of a raw fetch.',
        },
        {
          selector: "CallExpression[callee.type='MemberExpression'][callee.object.name=/^(window|globalThis|self)$/][callee.property.name='fetch']",
          message: 'Use the API client in src/api/client.ts instead of a raw fetch.',
        },
      ],
    },
  },
  {
    // The desktop shell grants the editor a fixed list of commands; one module
    // speaks it, so nothing else can call a command the shell refuses.
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/desktop/host.ts', 'src/desktop/host.test.ts'],
    rules: {
      'no-restricted-properties': [
        'error',
        { property: '__TAURI__', message: 'Talk to the desktop shell through src/desktop/host.ts.' },
      ],
    },
  },
  prettier,
];
