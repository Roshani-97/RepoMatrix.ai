// Checks that the results page is honest about what the server did and did not find.
// Run with: node --test frontend/tests/results.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadPage } = require('./page');

const commit = {
  source: 'GitHub', sha: 'abc1234', author: 'Ada', date: 'May 1, 2026', message: 'Fix it',
  total_additions: 1, total_deletions: 0, files_changed: [], shortened: false,
};
const explanation = {
  problem: 'p', thinking: 't', bug_before: 'Yes it broke.', still_relevant: 'Yes it is.', lesson: 'l', partial: false,
};

async function show(changes = {}) {
  const { page, output } = loadPage(() => ({
    success: true, commit, explanation, web_evidence: [], similar_patterns: [], ...changes,
  }));
  await page.analyzeCommit();
  return output();
}

test('a shortened commit says so', async () => {
  assert.match(await show({ commit: { ...commit, shortened: true } }), /only part of it was loaded/i);
  assert.match(await show({ explanation: { ...explanation, partial: true } }), /AI saw only part/i);
});

test('a complete commit has no such notes', async () => {
  assert.doesNotMatch(await show(), /only part/i);
});
