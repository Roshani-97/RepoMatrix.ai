// Loads the real script from index.html with a minimal stand-in for the browser.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '..', '..', 'public', 'index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*)<\/script>/)[1];

// respond(url, options) returns the JSON for a request, or throws to simulate a failure.
function loadPage(respond) {
  const elements = {};
  const timers = [];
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
    requestAnimationFrame() {}, clearInterval() {}, clearTimeout() {},
    setTimeout(run, delay) { timers.push({ run, delay }); },
    setInterval(run, delay) { timers.push({ run, delay }); },
    URL, URLSearchParams,
    fetch: async (url, options) => ({ json: async () => respond(url, options) }),
  });
  vm.runInContext(script, page);
  const text = id => page.document.getElementById(id).textContent;
  return { page, timers, text, output: () => elements.results.innerHTML };
}

module.exports = { loadPage };
