// Checks the message shown while Render's free server wakes up.
// Run with: node --test frontend/tests/loading.test.js
const test = require('node:test');
const assert = require('node:assert');
const { loadPage } = require('./page');

const never = new Promise(() => {});
const settle = () => new Promise(resolve => setImmediate(resolve));
const isHealth = url => url === '/api/health';

function runTimers(timers, delay) {
  timers.filter(t => t.delay === delay).forEach(t => t.run());
}

test('opening the page starts waking the server', async () => {
  const urls = [];
  loadPage(url => { urls.push(url); return never; });
  await settle();
  assert.deepStrictEqual(urls, ['/api/health']);
});

test('every mode explains the wait while the server is asleep', async () => {
  for (const run of ['analyzeCommit', 'getGitGuide', 'findIssues']) {
    const { page, timers, text } = loadPage(() => never);
    page.selectConcept({ classList: { add() {} } }, 'commits');
    page[run]();
    assert.strictEqual(text('wakeNotice'), '', 'not shown straight away');
    runTimers(timers, 4000);
    assert.match(text('wakeNotice'), /waking up.*about a minute/i);
  }
});

test('nothing is shown when the server is awake', async () => {
  const { page, timers, text } = loadPage(url => isHealth(url) ? { status: 'running' } : never);
  page.analyzeCommit();
  await settle();
  runTimers(timers, 4000);
  assert.strictEqual(text('wakeNotice'), '');
});

test('the notice goes away once the server answers', async () => {
  let wake;
  const asleep = new Promise(resolve => { wake = resolve; });
  const { page, timers, text } = loadPage(url => isHealth(url) ? asleep : never);
  page.analyzeCommit();
  runTimers(timers, 4000);
  assert.notStrictEqual(text('wakeNotice'), '');
  wake({ status: 'running' });
  await settle();
  assert.strictEqual(text('wakeNotice'), '');
});

test('progress steps wait until the server is awake', async () => {
  const { page, timers, text } = loadPage(() => never);
  page.analyzeCommit();
  runTimers(timers, 2500);
  assert.strictEqual(text('loadingStep'), '');
});

test('a failed connection gives advice a visitor can follow', async () => {
  for (const run of ['analyzeCommit', 'getGitGuide', 'findIssues']) {
    const { page, output } = loadPage(() => { throw new Error('offline'); });
    page.selectConcept({ classList: { add() {} } }, 'commits');
    await page[run]();
    assert.match(output(), /try again/i);
    assert.doesNotMatch(output(), /flask|python app\.py|backend/i);
  }
});
