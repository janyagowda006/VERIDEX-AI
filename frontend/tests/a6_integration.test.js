import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { listConnectedSources } from '../src/api/datasets.js';
import * as apiClient from '../src/api/client.js';

const FRONTEND_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

describe('A6 — Frontend Connectivity, SPA Routing & Live API Defaults', () => {
  test('Render SPA _redirects fallback exists and rewrites to /index.html 200', () => {
    const redirectsPath = path.join(FRONTEND_DIR, 'public', '_redirects');
    assert.equal(fs.existsSync(redirectsPath), true);
    const content = fs.readFileSync(redirectsPath, 'utf8').trim();
    assert.equal(content, '/* /index.html 200');
  });

  test('listConnectedSources handles array-shaped backend SchemaContext', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url) => {
      assert.equal(url, '/api/tools/sql-schema');
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => ({
          tables: [
            {
              name: 'customers',
              columns: [
                { name: 'customer_id', type: 'VARCHAR', nullable: false, primary_key: true },
                { name: 'region', type: 'VARCHAR', nullable: false, primary_key: false }
              ],
              foreign_keys: []
            }
          ]
        })
      };
    };

    try {
      const sources = await listConnectedSources();
      assert.equal(sources.length, 1);
      assert.equal(sources[0].name, 'customers');
      assert.deepEqual(sources[0].columns, ['customer_id', 'region']);
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('DataSourcesView imports exported uploadDataset and reads row_count', () => {
    assert.equal(typeof apiClient.uploadDataset, 'function');
    const src = fs.readFileSync(
      path.join(FRONTEND_DIR, 'src', 'components', 'views', 'DataSourcesView.jsx'),
      'utf8'
    );
    assert.equal(src.includes('uploadDataSource'), false);
    assert.match(src, /import\s*\{\s*uploadDataset\s*\}\s*from\s*'\.\.\/\.\.\/api\/client\.js'/);
    assert.match(src, /res\.row_count/);
  });

  test('App.jsx, QuestionInput, DecisionView, and InvestigationWorkspaceView default to live API mode without mock toggle', () => {
    const appSrc = fs.readFileSync(path.join(FRONTEND_DIR, 'src', 'App.jsx'), 'utf8');
    const qiSrc = fs.readFileSync(path.join(FRONTEND_DIR, 'src', 'components', 'QuestionInput.jsx'), 'utf8');
    const dvSrc = fs.readFileSync(path.join(FRONTEND_DIR, 'src', 'components', 'views', 'DecisionView.jsx'), 'utf8');
    const wsSrc = fs.readFileSync(path.join(FRONTEND_DIR, 'src', 'components', 'views', 'InvestigationWorkspaceView.jsx'), 'utf8');

    assert.match(appSrc, /const useMock = false;/);
    assert.equal(appSrc.includes('setUseMock'), false);
    assert.equal(appSrc.includes('Toggle between Live Backend Mode and Offline Mock Mode'), false);
    assert.equal(appSrc.includes('workspaceName="Acme Retail"'), false);
    assert.equal(appSrc.includes('14.2'), false);
    assert.equal(qiSrc.includes('mode-toggle-switch'), false);
    assert.match(dvSrc, /useMock = false/);
    assert.match(wsSrc, /useMock = false/);
  });
});
