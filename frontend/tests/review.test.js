import { test, describe } from 'node:test';
import assert from 'node:assert/strict';

import { submitReview } from '../src/api/review.js';
import { VeridexApiError } from '../src/api/core.js';

describe('A5 — Human Approval Accountability Review API', () => {
  test('submitReview rejects invalid status values', async () => {
    await assert.rejects(
      async () => {
        await submitReview('inv_123', 'INVALID_STATUS', null);
      },
      /Invalid review status/
    );
  });

  test('submitReview rejects missing or whitespace investigation ID', async () => {
    await assert.rejects(
      async () => {
        await submitReview('', 'APPROVED', null);
      },
      /Investigation ID is required/
    );
    await assert.rejects(
      async () => {
        await submitReview('   ', 'APPROVED', null);
      },
      /Investigation ID is required/
    );
  });

  test('submitReview refuses fabricated mock review responses', async () => {
    await assert.rejects(
      async () => {
        await submitReview('inv_123', 'APPROVED', null, 'note', true);
      },
      /Mock review submission is disabled/
    );
  });

  test('submitReview never sends spoofable reviewer_id and returns server response', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url, options) => {
      assert.equal(url, '/api/investigations/inv_target_01/review');
      assert.equal(options.method, 'POST');
      const body = JSON.parse(options.body);
      assert.equal(body.review_status, 'APPROVED');
      assert.equal('reviewer_id' in body, false);
      assert.equal(body.review_notes, 'Verified regional SQL calculations.');

      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          investigation_id: 'inv_target_01',
          review_status: 'APPROVED',
          review_count: 1,
          latest_review: {
            review_id: 'rev_999',
            investigation_id: 'inv_target_01',
            reviewer_id: 'usr_reviewer_jwt',
            review_status: 'APPROVED',
            review_notes: 'Verified regional SQL calculations.',
            reviewed_at: '2026-11-08T14:30:00Z'
          }
        })
      };
    };

    try {
      const res = await submitReview(
        'inv_target_01',
        'APPROVED',
        'spoofed_attacker_id',
        'Verified regional SQL calculations.'
      );
      assert.equal(res.review_status, 'APPROVED');
      assert.equal(res.latest_review.reviewer_id, 'usr_reviewer_jwt');
      assert.equal(res.review_count, 1);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('submitReview handles backend self-review rejection (403)', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () => ({
      ok: false,
      status: 403,
      headers: { get: () => 'application/json' },
      json: async () => ({
        detail: 'Self-Review Blocked: You cannot review an investigation you initiated.'
      })
    });

    try {
      await assert.rejects(
        async () => {
          await submitReview('inv_target_01', 'APPROVED', null);
        },
        (err) => {
          assert(err instanceof VeridexApiError);
          assert.equal(err.status, 403);
          assert.ok(err.detail.includes('Self-Review Blocked'));
          return true;
        }
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('submitReview surfaces 401 and 404 failures without faking success', async () => {
    const originalFetch = globalThis.fetch;
    try {
      for (const [status, detail] of [[401, 'Not authenticated'], [404, 'Not found']]) {
        globalThis.fetch = async () => ({
          ok: false,
          status,
          headers: { get: () => 'application/json' },
          json: async () => ({ detail })
        });
        await assert.rejects(
          async () => {
            await submitReview('inv_missing', 'FLAGGED', null);
          },
          (err) => err instanceof VeridexApiError && err.status === status
        );
      }
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});
