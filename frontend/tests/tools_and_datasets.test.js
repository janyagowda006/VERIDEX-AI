import { test, describe } from 'node:test';
import assert from 'node:assert/strict';

import { getHealth, getSqlSchema, runSqlQuery } from '../src/api/tools.js';
import { uploadDataset } from '../src/api/datasets.js';

describe('Phase 9 — Tools, Schema Inspection & Dataset Uploads', () => {
  test('getHealth queries /health without auth headers', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url, options) => {
      assert.equal(url, '/health');
      assert.equal(options.headers['Authorization'], undefined);
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({ status: 'ok' })
      };
    };

    try {
      const res = await getHealth();
      assert.equal(res.status, 'ok');
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('getSqlSchema queries /api/tools/sql-schema', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url) => {
      assert.equal(url, '/api/tools/sql-schema');
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          tables: {
            customers: { columns: ['customer_id', 'customer_name', 'region'] },
            orders: { columns: ['order_id', 'customer_id', 'order_status'] }
          },
          relationships: [],
          table_row_counts: { customers: 150, orders: 1500 }
        })
      };
    };

    try {
      const schema = await getSqlSchema();
      assert.equal(schema.table_row_counts.customers, 150);
      assert(schema.tables.orders);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('getSqlSchema normalizes array-shaped backend SchemaContext', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url) => {
      assert.equal(url, '/api/tools/sql-schema');
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          tables: [
            { name: 'customers', columns: [{ name: 'customer_id', type: 'VARCHAR', nullable: false, primary_key: true }], foreign_keys: [] },
            { name: 'orders', columns: [{ name: 'order_id', type: 'VARCHAR', nullable: false, primary_key: true }], foreign_keys: [] }
          ]
        })
      };
    };

    try {
      const schema = await getSqlSchema();
      assert.equal(schema.tables.customers.name, 'customers');
      assert.equal(schema.tables.orders.columns[0].name, 'order_id');
      assert.equal(Array.isArray(schema.raw_tables), true);
      assert.equal(schema.raw_tables.length, 2);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('runSqlQuery dispatches backend SQLQueryRequest contract ({ sql, max_rows })', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url, options) => {
      assert.equal(url, '/api/tools/sql-query');
      assert.equal(options.method, 'POST');
      const body = JSON.parse(options.body);
      assert.equal(body.sql, 'SELECT region, count(*) FROM customers GROUP BY region');
      assert.equal(body.query, undefined);
      assert.equal(body.max_rows, 100);

      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          success: true,
          sql: body.sql,
          columns: ['region', 'count'],
          data: [{ region: 'North', count: 40 }, { region: 'South', count: 35 }],
          row_count: 2,
          metadata: { execution_time_ms: 12.5 }
        })
      };
    };

    try {
      const result = await runSqlQuery('SELECT region, count(*) FROM customers GROUP BY region');
      assert.equal(result.columns.length, 2);
      assert.equal(result.data.length, 2);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('runSqlQuery forwards validated custom max_rows and rejects out-of-range values', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (_url, options) => {
      const body = JSON.parse(options.body);
      assert.equal(body.max_rows, 25);
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({ success: true, sql: body.sql, row_count: 0 })
      };
    };

    try {
      await runSqlQuery('SELECT 1', null, 25);
      await assert.rejects(() => runSqlQuery('   '), /SQL query string is required/);
      await assert.rejects(() => runSqlQuery('SELECT 1', null, 0), /max_rows must be an integer/);
      await assert.rejects(() => runSqlQuery('SELECT 1', null, 1001), /max_rows must be an integer/);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('uploadDataset validates file extension', async () => {
    const invalidFile = {
      name: 'malicious.exe',
      size: 1024
    };

    await assert.rejects(
      async () => {
        await uploadDataset(invalidFile);
      },
      /Unsupported file format/
    );
  });

  test('uploadDataset validates maximum file size (25MB aligned with backend)', async () => {
    const oversizedFile = {
      name: 'large_dataset.csv',
      size: 26 * 1024 * 1024
    };

    await assert.rejects(
      async () => {
        await uploadDataset(oversizedFile);
      },
      /25 MB/
    );
  });
});

