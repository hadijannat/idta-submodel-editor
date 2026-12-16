import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { Evaluator, Lexer, Parser, data } from '@actions/expressions';

// Read the actual job condition from the workflow pin test via stdin.
const tokens = new Lexer(readFileSync(0, 'utf8')).lex().tokens;
const guard = new Parser(tokens, ['github'], []).parse();

function check(eventName, event, expected) {
  const github = { event_name: eventName, event };
  const context = JSON.parse(JSON.stringify({ github }), data.reviver);
  const actual = new Evaluator(guard, context).evaluate().coerceString();
  assert.equal(actual, String(expected), JSON.stringify(github));
}

const request = { author_association: 'OWNER', body: 'Please @Claude review' };
const events = {
  issues: 'issue',
  issue_comment: 'comment',
  pull_request_review: 'review',
  pull_request_review_comment: 'comment',
};

for (const [name, field] of Object.entries(events)) {
  // A trusted mention in the existing thread must never authorize a new reply.
  const thread = name === 'issue_comment' ? { issue: request } : { pull_request: request };
  const message = (value) => ({ ...thread, [field]: value });
  for (const role of ['OWNER', 'MEMBER', 'COLLABORATOR']) {
    check(name, message({ ...request, author_association: role }), true);
  }
  check(name, message({ ...request, body: 'Looks good' }), false);
  check(name, message({ ...request, body: null }), false);
  check(name, message({ ...request, author_association: 'CONTRIBUTOR' }), false);
  check(name, message({ ...request, author_association: 'NONE' }), false);
  check(name, message({ body: request.body }), false);
  check(name, {}, false);
}

check('issues', { issue: { ...request, title: '@claude help', body: null } }, true);
check('issues', { issue: { title: '@claude help', author_association: 'NONE' } }, false);
check('pull_request', { pull_request: request }, false);
