import React, { useState } from 'react';
import { CandidateComparisonChart } from '../visualization/CandidateComparisonChart.jsx';
import { CriteriaThresholdView } from '../visualization/CriteriaThresholdView.jsx';
import { HumanReviewPanel } from '../HumanReviewPanel.jsx';
import { downloadInvestigationReport } from '../../api/client.js';

/**
 * Dedicated Decision Intelligence View matching the official VERIDEX interactive prototype.
 * Presentation-only: displays backend-evaluated criteria, rankings, recommendations, and robustness.
 */
export function DecisionView({
  data = null,
  selectedEvidenceId = null,
  onSelectEvidence = null,
  onNavigate = null,
  currentUser = null,
  useMock = false
}) {
  const [valueMode, setValueMode] = useState('norm'); // 'norm' | 'raw'
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState(null);

  const userRole = currentUser?.role || 'ANALYST';
  const canExport = ['REVIEWER', 'AUDITOR', 'ADMIN'].includes(userRole);

  const analysis = data?.analysis;
  const recommendation = analysis?.recommendation;
  const robustness = analysis?.robustness;
  const rankings = analysis?.rankings || [];
  const criteria = analysis?.criteria_evaluated || [];
  const evidenceList = data?.evidence || [];
  const supportingIds = Array.isArray(recommendation?.supporting_evidence_ids)
    ? recommendation.supporting_evidence_ids
    : [];
  const limitations = Array.isArray(recommendation?.limitations)
    ? recommendation.limitations
    : [];

  if (!analysis) {
    return (
      <div className="view-shell decision-view-shell" role="region" aria-label="Decision Intelligence">
        <div className="card placeholder-card">
          <div className="card-header-row">
            <h2 className="section-heading">Decision Intelligence</h2>
          </div>
          <p>No active decision intelligence analysis is currently available.</p>
          <p className="summary-desc">
            Execute an investigation from the Investigations workspace to evaluate criteria, rank candidates, and produce traceable recommendations.
          </p>
          <div>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onNavigate && onNavigate('investigations')}
            >
              Open Investigations Workspace →
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Supporting evidence items for the bottom card
  const supportingEvidenceItems = evidenceList.filter((e) =>
    supportingIds.includes(e.evidence_id)
  );

  // C13 standardized ranking contract: prefer candidate_id over legacy keys, never fabricate defaults
  const topCandidate = rankings[0]?.candidate_id
    || rankings[0]?.region
    || rankings[0]?.candidate
    || null;

  const rawTopScore = rankings[0]?.score;
  const topScore = typeof rawTopScore === 'number' && Number.isFinite(rawTopScore)
    ? rawTopScore.toFixed(2)
    : (rawTopScore !== undefined && rawTopScore !== null ? String(rawTopScore) : '—');

  const robustnessStatus = robustness?.status || recommendation?.robustness_status || 'INSUFFICIENT_EVIDENCE';
  const robustnessBadgeClass = robustnessStatus === 'STABLE'
    ? 'b-ok'
    : robustnessStatus === 'SENSITIVE'
      ? 'b-warn'
      : 'b-neu';

  const robustnessLabel = robustnessStatus === 'STABLE'
    ? '✓ Stable'
    : robustnessStatus === 'SENSITIVE'
      ? '◐ Sensitive'
      : '○ Insufficient';

  const thresholdCriteria = criteria.filter((c) => c.operator && c.threshold_value !== undefined);
  const invId = data?.metadata?.investigation_id || data?.investigation_id || null;
  const ownerId = data?.owner_id || data?.metadata?.owner_id || null;

  const handleExport = async (format) => {
    if (!canExport) return;
    if (!invId) {
      setExportError('Cannot export report: missing persisted investigation ID.');
      return;
    }
    setExporting(true);
    setExportError(null);
    try {
      await downloadInvestigationReport(invId, format, useMock);
    } catch (err) {
      setExportError(err?.detail || err?.message || 'Export failed.');
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="view-shell decision-view-shell" role="region" aria-label="Decision Intelligence Dashboard">
      {/* Breadcrumb Navigation */}
      <div className="view-breadcrumb-row">
        <button
          type="button"
          className="breadcrumb-link-btn"
          onClick={() => onNavigate && onNavigate('decisions')}
        >
          Decisions
        </button>
        <span className="crumb-sep">/</span>
        <span className="crumb-context">
          {invId ? `from ${invId}` : 'unsaved investigation'}
        </span>
      </div>

      {/* Title & Subtitle */}
      <div className="decision-view-header">
        <h1 className="decision-view-title">{data?.question || 'Decision Intelligence Analysis'}</h1>
        <p className="decision-view-subtitle">
          {rankings.length} candidate(s) · {criteria.length} criteria · {thresholdCriteria.length} threshold condition(s)
        </p>
      </div>

      {/* Recommendation Hero Card */}
      <div className="card decision-hero-rec-card">
        <div className="rec-main-col">
          <span className="cap-label">Recommendation</span>
          <h2 className="rec-headline">
            {recommendation?.action_title || (topCandidate ? `Top ranked candidate: ${topCandidate}` : 'No recommendation available')}
          </h2>
          <p className="rec-rationale-text">
            {recommendation?.rationale || 'Insufficient backend ranking evidence to formulate a specific recommendation.'}
          </p>
          {limitations.length > 0 && (
            <ul className="rec-limitations-list" aria-label="Recommendation limitations" style={{ marginTop: '8px', fontSize: '0.85rem', color: 'var(--text-secondary)' }}>
              {limitations.map((lim, idx) => (
                <li key={idx}>{lim}</li>
              ))}
            </ul>
          )}
          <div className="rec-supporting-eids">
            <span>Supported by:</span>
            {supportingIds.length > 0 ? supportingIds.map((eid) => (
              <button
                key={eid}
                type="button"
                className={`evidence-tag-btn ${selectedEvidenceId === eid ? 'active-eid' : ''}`}
                onClick={() => {
                  if (onSelectEvidence) onSelectEvidence(eid);
                  if (onNavigate) onNavigate('evidence');
                }}
                title={`Inspect evidence ${eid}`}
              >
                {eid}
              </button>
            )) : (
              <span className="summary-desc">No supporting evidence IDs attached.</span>
            )}
          </div>
        </div>

        <div className="rec-side-col">
          <span className="cap-label">Lead Score</span>
          <div className="rec-score-display">{topScore}</div>
          <div>
            <span className={`status-badge ${robustnessBadgeClass}`}>
              {robustnessLabel}
            </span>
          </div>
          <div style={{ marginTop: '8px', display: 'flex', flexDirection: 'column', gap: '6px', alignItems: 'flex-end' }}>
            <button
              type="button"
              className="text-link-btn"
              onClick={() => onNavigate && onNavigate('robustness')}
            >
              View robustness →
            </button>
            <div className="export-btn-group" role="group" aria-label="Export decision report">
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={exporting || !canExport || !invId}
                title={!canExport ? 'Export requires REVIEWER, AUDITOR, or ADMIN role' : (!invId ? 'Missing persisted investigation ID' : 'Export JSON audit report')}
                onClick={() => handleExport('json')}
              >
                Export JSON
              </button>
              <button
                type="button"
                className="btn btn-outline btn-sm"
                disabled={exporting || !canExport || !invId}
                title={!canExport ? 'Export requires REVIEWER, AUDITOR, or ADMIN role' : (!invId ? 'Missing persisted investigation ID' : 'Export Markdown audit report')}
                onClick={() => handleExport('markdown')}
              >
                Export Markdown
              </button>
            </div>
            {exportError && (
              <div className="review-message message-error" role="alert" style={{ fontSize: '0.78rem' }}>
                {exportError}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Human Review & Approval Integration */}
      <div className="decision-approval-container">
        <HumanReviewPanel
          key={invId || 'no_investigation'}
          investigationId={invId}
          investigationStatus={
            data?.status || (robustnessStatus === 'SENSITIVE' ? 'REQUIRES_REVIEW' : 'COMPLETED')
          }
          latestReview={data?.latest_review || null}
          reviewCount={data?.review_count || 0}
          useMock={useMock}
          currentUser={currentUser}
          ownerId={ownerId}
        />
      </div>

      {/* Two-Column Grid matching Prototype */}
      <div className="decision-layout-cols">
        {/* Left Column Stack */}
        <div className="decision-stack-col">
          {/* Candidate Comparison Card with Toggle */}
          <div className="card decision-panel-card">
            <div className="card-header-row">
              <span className="cap-label">Candidate comparison</span>
              <div className="seg-control" role="group" aria-label="Values Presentation Mode">
                <button
                  type="button"
                  className={`seg-btn ${valueMode === 'norm' ? 'active' : ''}`}
                  onClick={() => setValueMode('norm')}
                >
                  Normalized
                </button>
                <button
                  type="button"
                  className={`seg-btn ${valueMode === 'raw' ? 'active' : ''}`}
                  onClick={() => setValueMode('raw')}
                >
                  Raw values
                </button>
              </div>
            </div>

            {/* Candidate Comparison Table */}
            <div className="table-responsive-wrapper">
              <table className="data-table candidate-eval-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Candidate</th>
                    {criteria.map((crit) => (
                      <th key={crit.criterion_id} style={{ textAlign: 'right' }}>
                        {crit.criterion_name}
                        <small className="table-header-sub">
                          {crit.metric_name ? `(${crit.metric_name})` : ''}
                        </small>
                      </th>
                    ))}
                    <th style={{ textAlign: 'right' }}>Score / Metric</th>
                  </tr>
                </thead>
                <tbody>
                  {rankings.length === 0 ? (
                    <tr>
                      <td colSpan={criteria.length + 3} className="summary-desc">
                        No ranked candidates returned by the backend.
                      </td>
                    </tr>
                  ) : rankings.map((cand, idx) => {
                    const candName = cand.candidate_id || cand.region || cand.candidate || cand.name || `Candidate #${idx + 1}`;
                    const isTop = idx === 0;
                    const rawScore = cand.score;
                    const displayScore = typeof rawScore === 'number' && Number.isFinite(rawScore)
                      ? rawScore.toFixed(2)
                      : (rawScore !== undefined && rawScore !== null ? String(rawScore) : '—');
                    const rawMetric = cand.gross_revenue ?? cand.metric_value ?? rawScore;
                    const displayVal = valueMode === 'raw'
                      ? (typeof rawMetric === 'number' && Number.isFinite(rawMetric) ? rawMetric.toLocaleString() : '—')
                      : displayScore;

                    return (
                      <tr key={candName} className={isTop ? 'highlight-row' : ''}>
                        <td className="rank-cell">{cand.rank ?? idx + 1}</td>
                        <td>
                          <strong>{candName}</strong>
                          {isTop && <span className="top-badge">Top Candidate</span>}
                        </td>
                        {criteria.map((crit) => {
                          const val = cand[crit.metric_name] ?? cand.details?.[crit.metric_name];
                          const fmtVal = typeof val === 'number' && Number.isFinite(val)
                            ? (valueMode === 'raw' ? val.toLocaleString() : val.toFixed(2))
                            : (val !== undefined && val !== null ? String(val) : '—');

                          return (
                            <td key={crit.criterion_id} style={{ textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                              {fmtVal}
                            </td>
                          );
                        })}
                        <td style={{ textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: 600 }}>
                          {displayVal}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Phase 9.5I Visual Candidate Comparison Chart */}
            <div style={{ marginTop: '1.25rem', paddingTop: '1rem', borderTop: '1px solid var(--line)' }}>
              <CandidateComparisonChart rankings={rankings} />
            </div>
          </div>

          {/* Score Composition Presentation Card */}
          <div className="card decision-panel-card">
            <div className="card-header-row">
              <span className="cap-label">Score composition</span>
            </div>
            <div className="score-composition-bars">
              {rankings.map((c, i) => {
                const candName = c.region || c.candidate || `Candidate #${i + 1}`;
                const val = c.gross_revenue || c.score || 100 - i * 25;
                const maxVal = rankings[0]?.gross_revenue || rankings[0]?.score || 100;
                const pct = Math.max(Math.min(Math.round((val / (maxVal || 1)) * 100), 100), 15);

                return (
                  <div key={candName} className="score-bar-row">
                    <span className="bar-label">{candName}</span>
                    <div className="bar-track">
                      <div
                        className="bar-fill"
                        style={{ width: `${pct}%`, backgroundColor: i === 0 ? 'var(--pr)' : 'var(--fact)' }}
                      />
                    </div>
                    <span className="bar-score-val">
                      {typeof val === 'number' ? (val > 1000 ? `${(val / 1000000).toFixed(2)}M` : val.toFixed(2)) : val}
                    </span>
                  </div>
                );
              })}
            </div>
            <div className="score-bars-legend">
              <span style={{ '--legend-color': 'var(--pr)' }}>Observed Metric</span>
              <span style={{ '--legend-color': 'var(--fact)' }}>Comparative Proportion</span>
            </div>
          </div>
        </div>

        {/* Right Column Stack */}
        <div className="decision-stack-col">
          {/* Criteria and Weights Card */}
          <div className="card decision-panel-card">
            <div className="card-header-row">
              <span className="cap-label">Criteria & threshold compliance</span>
            </div>
            <CriteriaThresholdView criteria={criteria} />
          </div>

          {/* Robustness Check Card */}
          {robustness && (
            <div className="card decision-panel-card">
              <div className="card-header-row">
                <span className="cap-label">Robustness check</span>
                <span className={`status-badge ${robustnessBadgeClass}`}>
                  {robustnessLabel}
                </span>
              </div>
              <div className="robustness-check-body">
                <p className="summary-desc">{robustness.explanation}</p>
                <div className="scenario-mini-list">
                  <div className="scenario-mini-item">
                    <span className="scenario-mini-name">Baseline Scenario</span>
                    <span className="scenario-mini-val">
                      {robustness.baseline_scenario?.result_summary?.top_candidate || topCandidate} ✓
                    </span>
                  </div>
                  {robustness.alternate_scenarios?.map((alt, idx) => (
                    <div key={idx} className="scenario-mini-item">
                      <span className="scenario-mini-name">
                        {alt.scenario_name?.replace(/_/g, ' ') || `Alternate #${idx + 1}`}
                      </span>
                      <span className={`scenario-mini-val ${alt.is_recommendation_changed ? 'val-changed' : 'val-stable'}`}>
                        {alt.result_summary?.second_candidate || topCandidate} {alt.is_recommendation_changed ? '◐' : '✓'}
                      </span>
                    </div>
                  ))}
                </div>
                <div className="robustness-footer-row">
                  <button
                    type="button"
                    className="text-link-btn"
                    onClick={() => onNavigate && onNavigate('robustness')}
                  >
                    View scenario tests →
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Supporting Evidence Card */}
          <div className="card decision-panel-card">
            <div className="card-header-row">
              <span className="cap-label">Supporting evidence</span>
              <button
                type="button"
                className="text-link-btn"
                onClick={() => onNavigate && onNavigate('evidence')}
              >
                Open Explorer →
              </button>
            </div>
            <div className="supporting-evidence-list">
              {(supportingEvidenceItems.length > 0 ? supportingEvidenceItems : evidenceList.slice(0, 3)).map((ev) => {
                const type = (ev.evidence_type || 'FACT').toUpperCase();
                const badgeClass = type === 'FACT' ? 'b-fact' : type === 'DERIVED_FACT' ? 'b-der' : 'b-inf';
                const label = type === 'DERIVED_FACT' ? 'Derived' : type === 'FACT' ? 'Fact' : 'Inference';

                return (
                  <div
                    key={ev.evidence_id}
                    className="supporting-ev-item pointer"
                    onClick={() => {
                      if (onSelectEvidence) onSelectEvidence(ev.evidence_id);
                      if (onNavigate) onNavigate('evidence');
                    }}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        if (onSelectEvidence) onSelectEvidence(ev.evidence_id);
                        if (onNavigate) onNavigate('evidence');
                      }
                    }}
                  >
                    <span className="evidence-id-pill">{ev.evidence_id}</span>
                    <span className={`evidence-type-badge ${badgeClass}`}>{label}</span>
                    <span className="supporting-ev-desc">{ev.description}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default DecisionView;
