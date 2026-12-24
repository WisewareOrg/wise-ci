import comments from '@eslint-community/eslint-plugin-eslint-comments';
import js from '@eslint/js';
import jsdoc from 'eslint-plugin-jsdoc';
import unsanitized from 'eslint-plugin-no-unsanitized';
import svelte from 'eslint-plugin-svelte';
import unicorn from 'eslint-plugin-unicorn';
import tseslint from 'typescript-eslint';

import exportListJsdoc from './eslint-rules/export-list-jsdoc.mjs';
import exportedApiTypes from './eslint-rules/exported-api-types.mjs';

const ascii = { regex: '^[A-Za-z0-9_$]*$', match: true };

const naming = [
  'error',
  { selector: 'default', format: ['strictCamelCase'], leadingUnderscore: 'forbid', trailingUnderscore: 'forbid', custom: ascii },
  { selector: 'variable', modifiers: ['const', 'global'], format: ['strictCamelCase', 'UPPER_CASE'], custom: ascii },
  { selector: 'variable', modifiers: ['destructured'], format: null, custom: ascii },
  { selector: 'variable', modifiers: ['destructured', 'const', 'global'], format: null, custom: ascii },
  { selector: 'parameter', modifiers: ['unused'], format: ['strictCamelCase'], leadingUnderscore: 'allow', custom: ascii },
  { selector: 'parameter', modifiers: ['destructured'], format: null, custom: ascii },
  { selector: ['property', 'method', 'accessor'], modifiers: ['requiresQuotes'], format: null },
  { selector: ['classMethod', 'classProperty', 'accessor'], modifiers: ['override'], format: null, custom: ascii },
  { selector: 'classProperty', modifiers: ['static', 'readonly'], format: ['strictCamelCase', 'UPPER_CASE'], custom: ascii },
  { selector: 'enumMember', format: ['UPPER_CASE'], custom: ascii },
  {
    selector: ['objectLiteralProperty', 'typeProperty'],
    format: ['strictCamelCase', 'snake_case'],
    leadingUnderscore: 'forbid',
    trailingUnderscore: 'forbid',
    custom: ascii,
  },
  {
    selector: ['class', 'typeAlias', 'enum'],
    format: ['StrictPascalCase'],
    leadingUnderscore: 'forbid',
    trailingUnderscore: 'forbid',
    custom: ascii,
  },
  { selector: 'typeParameter', format: ['PascalCase'], leadingUnderscore: 'forbid', trailingUnderscore: 'forbid', custom: ascii },
  {
    selector: 'interface',
    format: ['StrictPascalCase'],
    leadingUnderscore: 'forbid',
    trailingUnderscore: 'forbid',
    custom: { regex: '^I[A-Z][a-z0-9]|[^A-Za-z0-9_$]', match: false },
  },
  { selector: ['objectLiteralProperty', 'typeProperty'], modifiers: ['requiresQuotes'], format: null },
  { selector: 'import', format: null, custom: ascii },
  {
    selector: 'import',
    modifiers: ['namespace'],
    format: ['strictCamelCase'],
    custom: ascii,
    filter: { regex: '^(\\$|THREE)$', match: false },
  },
];

const restrictedSyntax = [
  { selector: 'ExportNamedDeclaration > VariableDeclaration[kind=/^(let|var)$/]', message: 'Do not export a mutable binding.' },
  { selector: 'PropertyDefinition > PrivateIdentifier.key', message: 'Do not use #private fields; use the private keyword.' },
  { selector: 'MethodDefinition > PrivateIdentifier.key', message: 'Do not use #private methods; use the private keyword.' },
  { selector: 'TSEnumDeclaration[const=true]', message: 'Do not use const enum.' },
];

const component = {
  selector: 'Program:not(:has(SvelteHTMLComment[value=/^\\s*@component/]))',
  message: 'A Svelte component needs a <!-- @component --> comment.',
};

export default [
  js.configs.recommended,
  ...tseslint.configs.strictTypeChecked,
  ...tseslint.configs.stylisticTypeChecked,
  ...svelte.configs.recommended,
  {
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: process.cwd(), extraFileExtensions: ['.svelte'] },
    },
  },
  { files: ['**/*.svelte'], languageOptions: { parserOptions: { parser: tseslint.parser } } },
  {
    plugins: {
      jsdoc,
      unicorn,
      '@eslint-community/eslint-comments': comments,
      'no-unsanitized': unsanitized,
      'wise-ci': { rules: { 'export-list-jsdoc': exportListJsdoc, 'exported-api-types': exportedApiTypes } },
    },
    linterOptions: { reportUnusedDisableDirectives: 'error' },
    settings: { jsdoc: { mode: 'typescript', tagNamePreference: { private: false, protected: false, public: false } } },
    rules: {
      '@typescript-eslint/array-type': ['error', { default: 'array-simple' }],
      complexity: ['error', { max: 15 }],
      'no-unsanitized/method': 'error',
      'no-unsanitized/property': 'error',
      'jsdoc/no-types': 'error',
      'jsdoc/require-jsdoc': [
        'error',
        {
          publicOnly: true,
          require: { FunctionDeclaration: true, ArrowFunctionExpression: true, FunctionExpression: true, ClassDeclaration: true },
          contexts: [
            'TSInterfaceDeclaration',
            'TSTypeAliasDeclaration',
            'TSEnumDeclaration',
            'ExportNamedDeclaration > VariableDeclaration',
            'TSDeclareFunction',
          ],
        },
      ],
      'jsdoc/check-tag-names': ['error', { typed: true }],
      'jsdoc/no-restricted-syntax': [
        'error',
        {
          contexts: [
            {
              comment: 'JsdocBlock:has(JsdocTag[tag=/^(public|beta|alias)$/])',
              context: 'any',
              message: 'A @public, @beta or @alias tag hides an export from knip.',
            },
          ],
        },
      ],
      'wise-ci/export-list-jsdoc': 'error',
      'wise-ci/exported-api-types': 'error',
      'no-warning-comments': ['error', { terms: ['istanbul ignore', 'v8 ignore', 'c8 ignore'], location: 'start' }],
      '@eslint-community/eslint-comments/require-description': 'error',
      '@eslint-community/eslint-comments/no-unlimited-disable': 'error',
      '@typescript-eslint/naming-convention': naming,
      'no-restricted-syntax': ['error', ...restrictedSyntax],
      'no-var': 'error',
      'prefer-const': 'error',
      'one-var': ['error', 'never'],
      'no-object-constructor': 'error',
      'guard-for-in': 'error',
      'func-style': ['error', 'declaration', { allowArrowFunctions: true }],
      'no-invalid-this': 'error',
      'prefer-rest-params': 'error',
      'prefer-spread': 'error',
      'no-multi-str': 'error',
      'no-implicit-coercion': 'error',
      eqeqeq: 'error',
      'default-case': 'error',
      'default-case-last': 'error',
      'no-fallthrough': 'error',
      'no-empty': 'error',
      'no-new-wrappers': 'error',
      'no-debugger': 'error',
      'no-eval': 'error',
      'no-new-func': 'error',
      'no-with': 'error',
      'no-extend-native': 'error',
      curly: ['error', 'multi-line'],
      radix: 'error',
      'prefer-arrow-callback': 'error',
      '@typescript-eslint/no-array-constructor': 'error',
      '@typescript-eslint/only-throw-error': 'error',
      '@typescript-eslint/explicit-member-accessibility': ['error', { accessibility: 'no-public' }],
      '@typescript-eslint/parameter-properties': ['error', { prefer: 'class-property' }],
      '@typescript-eslint/no-extraneous-class': 'error',
      '@typescript-eslint/no-namespace': 'error',
      '@typescript-eslint/no-useless-constructor': 'error',
      '@typescript-eslint/consistent-type-definitions': ['error', 'interface'],
      '@typescript-eslint/no-inferrable-types': 'error',
      '@typescript-eslint/no-explicit-any': 'error',
      '@typescript-eslint/consistent-type-assertions': ['error', { assertionStyle: 'as', objectLiteralTypeAssertions: 'never' }],
      '@typescript-eslint/ban-ts-comment': 'error',
      '@typescript-eslint/no-unnecessary-type-parameters': 'error',
      '@typescript-eslint/no-non-null-assertion': 'off',
      'unicorn/no-array-callback-reference': 'error',
      'unicorn/number-literal-case': 'error',
    },
  },
  {
    files: ['**/*.{ts,mts,cts}'],
    ignores: ['**/*.config.{ts,mts,cts}'],
    rules: {
      'no-restricted-exports': [
        'error',
        { restrictDefaultExports: { direct: true, named: true, defaultFrom: true, namedFrom: true, namespaceFrom: true } },
      ],
    },
  },
  { files: ['**/*.svelte'], rules: { 'no-restricted-syntax': ['error', ...restrictedSyntax, component] } },
];
