// Runs the real script from index.html with hostile data and checks the HTML it builds.
// Run with: node --test frontend/tests/escaping.test.js
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*)<\/script>/)[1];
const EVIL = `"><img src=x onerror=alert(1)>' onmouseover='alert(1)`;
const EVIL_URL = 'javascript:alert(1)';

function loadPage(response) {
  const elements = {};
  // Accepts any canvas call the page makes and does nothing.
  const canvasContext = new Proxy({}, {
    get: () => () => ({ addColorStop() {} }),
    set: () => true,
  });
  const element = () => ({
    value: 'x', innerHTML: '', textContent: '', style: {}, classList: { add() {}, remove() {} },
    addEventListener() {}, getContext: () => canvasContext,
  });
  const page = vm.createContext({
    document: {
      getElementById: id => (elements[id] ??= element()),
      querySelectorAll: () => [],
    },
    window: { addEventListener() {}, innerWidth: 800, innerHeight: 600 },
    innerWidth: 800, innerHeight: 600,
    requestAnimationFrame() {}, setTimeout() {}, setInterval() {}, clearInterval() {},
    URL, URLSearchParams,
    fetch: async () => ({ json: async () => response }),
  });
  vm.runInContext(script, page);
  return { page, output: () => elements.results.innerHTML };
}

function assertSafe(output) {
  assert.ok(output.includes('&lt;img'), 'the hostile text should be shown, escaped');
  assert.ok(!output.includes('<img'), 'no injected tag');
  assert.ok(!output.includes(`' onmouseover='`), 'no attribute breakout with single quotes');
  assert.ok(!output.includes('"><img'), 'no attribute breakout with double quotes');
  assert.ok(!/href="\s*javascript:/i.test(output), 'no javascript: link');
}

test('commit results', async () => {
  const link = { url: EVIL_URL, title: EVIL, snippet: EVIL, source_type: EVIL, repo: EVIL };
  const { page, output } = loadPage({
    success: true,
    commit: {
      source: EVIL, sha: EVIL, author: EVIL, date: EVIL, message: EVIL,
      total_additions: EVIL, total_deletions: EVIL,
      files_changed: [{ filename: EVIL, status: EVIL, additions: EVIL, deletions: EVIL, patch: '+' + EVIL }],
    },
    explanation: { problem: EVIL, thinking: EVIL, bug_before: EVIL, still_relevant: EVIL, lesson: EVIL },
    web_evidence: [link, { ...link, url: 'https://a.example/' + EVIL }],
    similar_patterns: [link],
    execution: { available: true, results: [{ file: EVIL, code: EVIL, output: EVIL, success: false }] },
  });
  await page.analyzeCommit(true);
  assert.ok(output().includes('execution'), 'results were rendered');
  assertSafe(output());
});

test('git guide results', async () => {
  const { page, output } = loadPage({
    success: true, repo: EVIL,
    explanation_sections: { what_it_is: EVIL, why_it_matters: EVIL, how_to_use_it: EVIL, pro_tip: EVIL },
    real_examples: [{ sha: EVIL, message: EVIL, author: EVIL, date: EVIL }],
    video: { url: EVIL_URL, title: EVIL, channel: EVIL, duration: EVIL },
  });
  page.selectConcept({ classList: { add() {} } }, 'commits');
  await page.getGitGuide();
  assertSafe(output());
});

test('issue results', async () => {
  const { page, output } = loadPage({
    success: true, count: EVIL,
    issues: [{ url: EVIL_URL, title: EVIL, body: EVIL, labels: [EVIL], repo: EVIL, created: EVIL }],
  });
  await page.findIssues();
  assertSafe(output());
});

test('error messages in every mode', async () => {
  for (const run of ['analyzeCommit', 'getGitGuide', 'findIssues']) {
    const { page, output } = loadPage({ success: false, error: EVIL });
    page.selectConcept({ classList: { add() {} } }, 'commits');
    await page[run]();
    assertSafe(output());
  }
});

test('zero is shown and normal links still work', () => {
  const { page } = loadPage({});
  assert.strictEqual(page.escapeHtml(0), '0');
  assert.strictEqual(page.escapeHtml(null), '');
  assert.strictEqual(page.safeUrl('https://a.example/x?a=1&b=2'), 'https://a.example/x?a=1&amp;b=2');
});
