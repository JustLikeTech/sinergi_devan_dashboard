import globals from 'globals';

const noDomHtml = {
  'no-restricted-syntax': [
    'error',
    {
      selector: 'AssignmentExpression[left.property.name=/^(innerHTML|outerHTML)$/]',
      message: 'Jangan isi innerHTML/outerHTML; bangun DOM dengan ui.h() atau <template>.',
    },
    {
      selector: "CallExpression[callee.property.name='insertAdjacentHTML']",
      message: 'Jangan pakai insertAdjacentHTML; bangun DOM dengan ui.h() atau <template>.',
    },
  ],
};

export default [
  { ignores: ['public/vendor/**', 'public/lama/**', 'node_modules/**'] },
  {
    files: ['**/*.js'],
    rules: {
      'no-dupe-keys': 'error',
      'no-redeclare': 'error',
      'no-undef': 'error',
      'no-unused-vars': 'error',
      ...noDomHtml,
    },
  },
  {
    files: ['public/js/**/*.js'],
    languageOptions: { ecmaVersion: 2022, sourceType: 'module', globals: { ...globals.browser, L: 'readonly' } },
  },
  {
    files: ['public/js/boot.js'],
    languageOptions: { ecmaVersion: 2022, sourceType: 'script', globals: { ...globals.browser } },
  },
  {
    files: ['tests/**/*.js', 'eslint.config.js'],
    languageOptions: { ecmaVersion: 2022, sourceType: 'module', globals: { ...globals.node } },
  },
];
