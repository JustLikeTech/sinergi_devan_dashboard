const globals = require('globals');

module.exports = [
  {
    files: ['**/*.js'],
    ignores: ['eslint.config.js'],
    languageOptions: {
      ecmaVersion: 2021,
      sourceType: 'script',
      globals: {
        ...globals.browser,
        L: 'readonly'
      }
    },
    rules: {
      'no-dupe-keys': 'error',
      'no-redeclare': 'error',
      'no-undef': 'error'
    }
  },
  {
    // auth.js defines these; app.js only consumes them.
    files: ['app.js'],
    languageOptions: {
      globals: {
        API_BASE: 'readonly',
        getToken: 'readonly',
        getUser: 'readonly',
        requireAuth: 'readonly',
        clearAuth: 'readonly'
      }
    }
  }
];
