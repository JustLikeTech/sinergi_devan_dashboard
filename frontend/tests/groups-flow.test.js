import test from 'node:test';
import assert from 'node:assert/strict';
import { canDissolve, groupActions, isMember, normalizeUsername } from '../public/js/lib/groups-flow.js';

const members = [{ user_id: 1, username: 'budi', group_role: 'leader' }, { user_id: 2, username: 'siti', group_role: 'member' }];

test('leader can add, remove anyone and leave', () => {
  const a = groupActions({ my_role: 'leader', members }, 1);
  assert.equal(a.canAdd, true);
  assert.equal(a.canRemove(members[1]), true);
  assert.equal(a.canRemove(members[0]), true);
  assert.equal(a.canLeave, true);
});

test('member can only remove self', () => {
  const a = groupActions({ my_role: 'member', members }, 2);
  assert.equal(a.canAdd, false);
  assert.equal(a.canRemove(members[0]), false);
  assert.equal(a.canRemove(members[1]), true);
  assert.equal(a.canLeave, true);
});

test('isMember compares usernames ignoring case and spaces', () => {
  assert.equal(isMember({ members }, ' budi '), true);
  assert.equal(isMember({ members }, 'BuDi'), true);
  assert.equal(isMember({ members }, 'andi'), false);
});

test('normalizeUsername trims and lowercases', () => {
  assert.equal(normalizeUsername('  SiTi_Rahayu '), 'siti_rahayu');
});

test('canDissolve: leader only', () => {
  assert.equal(canDissolve({ members }, { id: 1 }), true);
  assert.equal(canDissolve({ members }, { id: 2 }), false);
  assert.equal(canDissolve({ members }, { id: 9 }), false);
});
