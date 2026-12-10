import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { parseStatus } from '../src/api.ts';

describe('health contract', () => {
  it('accepts API response', () => {
    assert.deepEqual(parseStatus({ status: 'ok' }), { status: 'ready' });
  });

  it('accepts agent response', () => {
    assert.deepEqual(parseStatus({ status: 'ok', agent_version: '0.2.0' }, true), {
      status: 'ready', version: '0.2.0',
    });
  });

  it('rejects invalid status and agent version', () => {
    assert.deepEqual(parseStatus(null), { status: 'unavailable' });
    assert.deepEqual(parseStatus({ status: 'ok' }, true), { status: 'unavailable' });
    assert.deepEqual(parseStatus({ status: 'ok', agent_version: 'invalid' }, true), {
      status: 'unavailable',
    });
  });
});
