import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const readSrc = (rel) => fs.readFileSync(path.join(__dirname, '..', 'src', rel), 'utf8');

describe('A8 — Live Report Exports & UX', () => {
  test('DecisionView, WorkspaceView, and InvestigationDetailView wire live role-gated export controls', () => {
    for (const viewPath of [
      'components/views/DecisionView.jsx',
      'components/views/WorkspaceView.jsx',
      'components/views/InvestigationDetailView.jsx'
    ]) {
      const src = readSrc(viewPath);
      assert.ok(src.includes('downloadInvestigationReport'), `${viewPath} must call downloadInvestigationReport`);
      assert.ok(src.includes('Export JSON'), `${viewPath} must expose Export JSON`);
      assert.ok(src.includes('Export Markdown'), `${viewPath} must expose Export Markdown`);
      assert.ok(src.includes('missing persisted investigation ID'), `${viewPath} must guard missing investigation ID`);
    }
  });

  test('WorkspaceView removes hardcoded tool-call count and latency placeholders', () => {
    const ws = readSrc('components/views/WorkspaceView.jsx');
    assert.equal(ws.includes("'6 tool calls'"), false);
    assert.equal(ws.includes("'3.4 s'"), false);
    assert.equal(ws.includes("'0.2s'"), false);
  });
});
