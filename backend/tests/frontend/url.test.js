// Checks which address is sent for the different ways people write a commit URL.
// Run with: node --test backend/tests/frontend/url.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadPage } = require('./page');

async function sentUrl(typed) {
  let sent;
  const { page } = loadPage((url, options) => {
    if (url === '/api/commit') sent = JSON.parse(options.body).url;
    return { success: false, error: 'x' };
  });
  page.document.getElementById('commitUrl').value = typed;
  await page.analyzeCommit();
  return sent;
}

test('addresses without https:// are completed', async () => {
  assert.strictEqual(await sentUrl('github.com/o/r/commit/abc1234'), 'https://github.com/o/r/commit/abc1234');
  assert.strictEqual(await sentUrl('www.github.com/o/r/commit/abc1234'), 'https://www.github.com/o/r/commit/abc1234');
  assert.strictEqual(await sentUrl('GitLab.com/o/r/-/commit/abc1234'), 'https://GitLab.com/o/r/-/commit/abc1234');
});

test('full addresses are not changed', async () => {
  for (const url of ['https://github.com/o/r/commit/abc1234', 'http://gitlab.com/o/r/-/commit/abc1234']) {
    assert.strictEqual(await sentUrl(url), url);
  }
});

test('owner/repo still means GitHub, even when the owner starts with http', async () => {
  assert.strictEqual(await sentUrl('o/r/commit/abc1234'), 'https://github.com/o/r/commit/abc1234');
  assert.strictEqual(await sentUrl('httpie/cli/commit/abc1234'), 'https://github.com/httpie/cli/commit/abc1234');
});

test('issue search sends the words and language as a safe query', async () => {
  let sent;
  const { page } = loadPage(url => {
    if (url.startsWith('/api/issues')) sent = url;
    return { success: true, count: 0, issues: [] };
  });
  page.document.getElementById('issueQuery').value = 'c++ & api?';
  page.document.getElementById('langSelect').value = 'cpp';
  await page.findIssues();
  const [path, query] = sent.split('?');
  assert.strictEqual(path, '/api/issues');
  assert.deepStrictEqual(Object.fromEntries(new URLSearchParams(query)), { q: 'c++ & api?', lang: 'cpp' });
});
