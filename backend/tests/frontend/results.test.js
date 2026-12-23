// Checks that the results page is honest about what the server did and did not find.
// Run with: node --test backend/tests/frontend/results.test.js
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

test('yes and no answers get matching badges', async () => {
  const yes = await show();
  assert.match(yes, /✓ bug existed/);
  assert.match(yes, /✓ still relevant/);
  const no = await show({ explanation: { ...explanation, bug_before: 'No, it is new.', still_relevant: 'no' } });
  assert.match(no, /✗ no bug before/);
  assert.match(no, /✗ outdated approach/);
});

test('a missing or unclear answer is not turned into a no', async () => {
  for (const answer of ['', undefined, 'Not enough information.', 'Nothing suggests one.']) {
    const html = await show({ explanation: { ...explanation, bug_before: answer, still_relevant: answer } });
    assert.doesNotMatch(html, /no bug before|outdated approach|bug existed|✓ still relevant/);
    assert.strictEqual(html.match(/\? unclear/g).length, 2);
  }
});

test('a failed search is not reported as finding nothing', async () => {
  const failed = await show({ web_evidence: null, similar_patterns: null });
  assert.strictEqual(failed.match(/web search was not available/gi).length, 2);
  assert.doesNotMatch(failed, /No related discussions found|No similar patterns found/);
  const empty = await show();
  assert.match(empty, /No related discussions found/);
  assert.match(empty, /No similar patterns found/);
});
