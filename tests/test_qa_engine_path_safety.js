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

test('confineToRepoRoot never lets a windows-style absolute path escape the repo', () => {
  // On Windows this is an absolute path outside the repo and must be rejected.
  // On POSIX "C:\Windows\..." is a legal file name, so the property to prove is
  // that the resolved path still stays inside the repo (no escape either way).
  if (process.platform === 'win32') {
    assert.throws(() => confineToRepoRoot('C:\\Windows\\system32\\config'), /escapes allowed directory/);
  } else {
    const p = confineToRepoRoot('C:\\Windows\\system32\\config');
    assert.ok(p.startsWith(REPO_ROOT + path.sep), `expected within repo, got ${p}`);
  }
});

test('confineToRepoRoot throws on absolute path outside repo (posix-style)', () => {
  assert.throws(() => confineToRepoRoot('/etc/passwd'), /escapes allowed directory/);
});
