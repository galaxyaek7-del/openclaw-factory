// Security regression test for lib/qa_engine.js path confinement.
// Verifies that a caller-supplied filePath cannot escape the project root.
//   node --test tests/test_qa_engine_path_safety.js
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('path');
const { confineToRepoRoot } = require('../lib/qa_engine.js');

const REPO_ROOT = path.resolve(__dirname, '..');

test('confineToRepoRoot allows a path inside the repo', () => {
  const p = confineToRepoRoot('books/demo.pdf');
  assert.ok(p.startsWith(REPO_ROOT + path.sep) || p === REPO_ROOT, `expected within repo, got ${p}`);
});

test('confineToRepoRoot throws on parent-escape relative path', () => {
  assert.throws(() => confineToRepoRoot('../../etc/passwd'), /escapes allowed directory/);
});

test('confineToRepoRoot throws on absolute path outside repo (windows-style)', () => {
  assert.throws(() => confineToRepoRoot('C:\\Windows\\system32\\config'), /escapes allowed directory/);
});

test('confineToRepoRoot throws on absolute path outside repo (posix-style)', () => {
  assert.throws(() => confineToRepoRoot('/etc/passwd'), /escapes allowed directory/);
});
