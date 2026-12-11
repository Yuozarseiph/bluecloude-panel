import test from 'node:test';
import assert from 'node:assert/strict';
import { defaultHostingRoots, validateHostingLayout, validHostingRoot } from '../src/hostingLayout.ts';

test('validHostingRoot accepts safe relative roots and rejects traversal or invalid segments', () => {
  assert.equal(validHostingRoot('public_html'), true);
  assert.equal(validHostingRoot('apps/web/public'), true);
  assert.equal(validHostingRoot('sub.example.test'), true);
  assert.equal(validHostingRoot(''), false);
  assert.equal(validHostingRoot('/etc/passwd'), false);
  assert.equal(validHostingRoot('../escape'), false);
  assert.equal(validHostingRoot('a/b/c/d/e/f/g/h/i'), false);
  assert.equal(validHostingRoot('UpperCase'), false);
});

test('defaultHostingRoots maps primary to public_html and others to domain name', () => {
  assert.deepEqual(defaultHostingRoots(['a.test', 'b.test'], 'a.test'), {
    'a.test': 'public_html',
    'b.test': 'b.test',
  });
});

test('validateHostingLayout rejects duplicates, nested roots, and invalid primary', () => {
  assert.equal(validateHostingLayout(['a.test', 'b.test'], 'a.test', { 'a.test': 'public_html', 'b.test': 'apps/b' }), '');
  assert.equal(validateHostingLayout(['a.test'], 'other.test', { 'a.test': 'public_html' }), 'invalid_primary');
  assert.equal(validateHostingLayout(['a.test', 'b.test'], 'a.test', { 'a.test': 'public_html', 'b.test': 'public_html' }), 'duplicate_root');
  assert.equal(validateHostingLayout(['a.test', 'b.test'], 'a.test', { 'a.test': 'apps', 'b.test': 'apps/web' }), 'nested_root');
  assert.equal(validateHostingLayout(['a.test', 'b.test'], 'a.test', { 'a.test': 'apps', 'b.test': 'apps-two' }), '');
});
