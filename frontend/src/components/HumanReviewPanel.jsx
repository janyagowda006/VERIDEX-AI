import React, { useState } from 'react';
import { submitReview } from '../api/client.js';

export function HumanReviewPanel({
  investigationId,
  investigationStatus = 'COMPLETED',
  latestReview = null,
  reviewCount = 0,
  useMock = false,
  currentUser = null,
  ownerId = null,
  onReviewSubmitted = null
}) {
  const [reviewStatus, setReviewStatus] = useState('');
  const [reviewNotes, setReviewNotes] = useState('');

  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewError, setReviewError] = useState(null);
  const [reviewSuccess, setReviewSuccess] = useState(null);

  const [currentLatestReview, setCurrentLatestReview] = useState(latestReview);
  const [currentReviewCount, setCurrentReviewCount] = useState(reviewCount);

  React.useEffect(() => {
    setCurrentLatestReview(latestReview);
    setCurrentReviewCount(reviewCount);
    setReviewError(null);
    setReviewSuccess(null);
  }, [investigationId, latestReview, reviewCount]);

  const authenticatedUserId = typeof currentUser?.user_id === 'string' ? currentUser.user_id.trim() : '';
  const hasAuthenticatedIdentity = Boolean(authenticatedUserId);
  const cleanInvestigationId = typeof investigationId === 'string' ? investigationId.trim() : '';
  const hasValidInvestigationId = Boolean(cleanInvestigationId);

  const isCompletedOrReviewable = investigationStatus !== 'IN_PROGRESS' && investigationStatus !== 'FAILED';
  const isFailed = investigationStatus === 'FAILED';
  const isRequiresReview = investigationStatus === 'REQUIRES_REVIEW';

  const userRole = currentUser?.role || null;
  const canUserReview = hasAuthenticatedIdentity && (userRole === 'REVIEWER' || userRole === 'ADMIN');
  const isSelfReview = Boolean(
    canUserReview && ownerId && authenticatedUserId === ownerId
  );
  const formDisabled = reviewLoading || !canUserReview || isSelfReview || !hasValidInvestigationId || useMock;

  const formatReviewError = (err) => {
    if (err?.status === 401) {
      return 'Authentication required (HTTP 401). Please sign in again to submit a review.';
    }
    if (err?.status === 403) {
      return err.detail || 'Forbidden (HTTP 403). You are not authorized to review this investigation.';
    }
    if (err?.status === 404) {
      return err.detail || `Investigation '${cleanInvestigationId}' was not found (HTTP 404).`;
    }
    return err?.detail || err?.message || 'Unable to submit review decision. Please try again.';
  };

  const handleReviewSubmit = async (e) => {
    e.preventDefault();
    if (reviewLoading) return;
    setReviewError(null);
    setReviewSuccess(null);

    if (!hasAuthenticatedIdentity) {
      setReviewError('Authenticated reviewer identity is unavailable. Please sign in before submitting a review.');
      return;
    }

    if (!canUserReview) {
      setReviewError('Review privileges required. Only REVIEWER or ADMIN accounts may submit reviews.');
      return;
    }

    if (isSelfReview) {
      setReviewError('Self-Review Blocked: You cannot review an investigation you initiated.');
      return;
    }

    if (!hasValidInvestigationId) {
      setReviewError('Cannot submit review: a valid investigation ID is required.');
      return;
    }

    if (!reviewStatus) {
      setReviewError('Please select a review decision (APPROVED, REJECTED, or FLAGGED).');
      return;
    }

    if (reviewNotes.length > 2000) {
      setReviewError('Review notes cannot exceed 2000 characters.');
      return;
    }

    setReviewLoading(true);

    try {
      const result = await submitReview(
        cleanInvestigationId,
        reviewStatus,
        null,
        reviewNotes.trim() || null,
        false
      );

      // Synchronize strictly from authoritative backend InvestigationDetailResponse
      const recordedStatus = result?.review_status || result?.latest_review?.review_status || null;
      const syncedLatest = result?.latest_review || (result?.review_id ? result : null);
      if (syncedLatest) {
        setCurrentLatestReview(syncedLatest);
      }
      if (typeof result?.review_count === 'number') {
        setCurrentReviewCount(result.review_count);
      } else if (Array.isArray(result?.reviews)) {
        setCurrentReviewCount(result.reviews.length);
      }

      if (!recordedStatus) {
        setReviewError('Server response did not confirm a recorded review status.');
        return;
      }

      setReviewSuccess(`Review decision successfully recorded as '${recordedStatus}'.`);
      setReviewStatus('');
      setReviewNotes('');
      if (typeof onReviewSubmitted === 'function') {
        onReviewSubmitted(result);
      }
    } catch (err) {
      setReviewError(formatReviewError(err));
    } finally {
      setReviewLoading(false);
    }
  };

  return (
    <div className={`card human-review-card ${isRequiresReview ? 'card-requires-review' : ''}`}>
      <div className="card-header">
        <div className="review-title-group">
          <span className="review-header-icon" aria-hidden="true">🛡️</span>
          <div>
            <h2>Human-in-the-Loop Audit & Review</h2>
            <p className="review-subtitle">
              Application-level analyst verification layer. Original AI evidence remains 100% immutable.
            </p>
          </div>
        </div>
        {isRequiresReview && (
          <span className="requires-review-badge animate-pulse">
            REQUIRES HUMAN REVIEW
          </span>
        )}
      </div>

      {isRequiresReview && (
        <div className="review-alert-banner">
          <span className="alert-icon" aria-hidden="true">⚠️</span>
          <div>
            <strong>Analyst Verification Recommended:</strong> Metric sensitivity test indicated perturbed candidate margin &lt;5.0%. Review evidence and record your decision below.
          </div>
        </div>
      )}

      {/* Auth & RBAC Warning Banners */}
      {!hasAuthenticatedIdentity && (
        <div className="review-alert-banner rbac-warning-banner" role="alert" style={{ backgroundColor: 'var(--bg-card-subtle)', borderColor: 'var(--border-medium)', color: 'var(--text-secondary)' }}>
          <span className="alert-icon" aria-hidden="true">🔒</span>
          <div>
            <strong>Authenticated Identity Unavailable:</strong> Sign in with an authorized <code>REVIEWER</code> or <code>ADMIN</code> account to submit reviews.
          </div>
        </div>
      )}

      {hasAuthenticatedIdentity && !canUserReview && (
        <div className="review-alert-banner rbac-warning-banner" style={{ backgroundColor: 'var(--bg-card-subtle)', borderColor: 'var(--border-medium)', color: 'var(--text-secondary)' }}>
          <span className="alert-icon" aria-hidden="true">🔒</span>
          <div>
            <strong>Review Privileges Required:</strong> Your role (<code>{userRole}</code>) has read-only access. HITL reviews require <code>REVIEWER</code> or <code>ADMIN</code> role.
          </div>
        </div>
      )}

      {!hasValidInvestigationId && (
        <div className="review-alert-banner" role="alert">
          <span className="alert-icon" aria-hidden="true">⚠️</span>
          <div>
            <strong>Investigation ID Unavailable:</strong> Save or open a persisted investigation before submitting a human review.
          </div>
        </div>
      )}

      {isSelfReview && (
        <div className="review-alert-banner self-review-banner" style={{ backgroundColor: 'var(--color-warning-bg)', borderColor: 'var(--color-warning-border)', color: 'var(--color-warning-text)' }}>
          <span className="alert-icon" aria-hidden="true">⚠️</span>
          <div>
            <strong>Self-Review Blocked:</strong> Enterprise separation of duties prohibits creators from reviewing their own investigations (Owner: <code>{ownerId}</code>).
          </div>
        </div>
      )}

      {/* Submission Form */}
      {isCompletedOrReviewable ? (
        <form onSubmit={handleReviewSubmit} className="review-form" noValidate>
          {/* Decision Selection Buttons */}
          <div className="form-group">
            <label className="field-label">
              Review Decision <span className="required-star">*</span>
            </label>
            <div className="review-decision-buttons" role="radiogroup" aria-label="Review decision choices">
              <button
                type="button"
                className={`decision-btn btn-approved ${reviewStatus === 'APPROVED' ? 'active' : ''}`}
                onClick={() => setReviewStatus('APPROVED')}
                disabled={formDisabled}
              >
                <span className="btn-icon" aria-hidden="true">✓</span>
                APPROVED
              </button>
              <button
                type="button"
                className={`decision-btn btn-rejected ${reviewStatus === 'REJECTED' ? 'active' : ''}`}
                onClick={() => setReviewStatus('REJECTED')}
                disabled={formDisabled}
              >
                <span className="btn-icon" aria-hidden="true">✕</span>
                REJECTED
              </button>
              <button
                type="button"
                className={`decision-btn btn-flagged ${reviewStatus === 'FLAGGED' ? 'active' : ''}`}
                onClick={() => setReviewStatus('FLAGGED')}
                disabled={formDisabled}
              >
                <span className="btn-icon" aria-hidden="true">⚑</span>
                FLAGGED
              </button>
            </div>
          </div>

          {/* Authenticated Reviewer Identity (Read-Only) */}
          <div className="form-group">
            <label className="field-label">Authenticated Reviewer</label>
            <div
              className="review-text-input"
              aria-readonly="true"
              data-testid="authenticated-reviewer-display"
              style={{ opacity: hasAuthenticatedIdentity ? 1 : 0.7 }}
            >
              {hasAuthenticatedIdentity ? (
                <>
                  <strong>{currentUser?.full_name || currentUser?.email || authenticatedUserId}</strong>{' '}
                  (<code>{authenticatedUserId}</code> · <code>{userRole}</code>)
                </>
              ) : (
                'Unavailable — sign in required'
              )}
            </div>
            <span className="field-helper-text">
              Derived automatically from your authenticated session and enforced server-side.
            </span>
          </div>

          {/* Review Notes Textarea */}
          <div className="form-group">
            <div className="label-with-counter">
              <label htmlFor="reviewNotesInput" className="field-label">
                Review Rationale / Notes <span className="optional-tag">(Optional)</span>
              </label>
              <span className={`char-counter ${reviewNotes.length > 1900 ? 'near-limit' : ''}`}>
                {reviewNotes.length} / 2000
              </span>
            </div>
            <textarea
              id="reviewNotesInput"
              className="review-textarea"
              rows={3}
              value={reviewNotes}
              onChange={(e) => setReviewNotes(e.target.value.slice(0, 2000))}
              placeholder="Add evidence verification details, domain context, or rationale..."
              disabled={formDisabled}
            />
          </div>

          {/* User Feedback Messages */}
          {reviewError && (
            <div className="review-message message-error" role="alert">
              <span className="msg-icon" aria-hidden="true">⚠️</span>
              <span>{reviewError}</span>
            </div>
          )}

          {reviewSuccess && (
            <div className="review-message message-success" role="status">
              <span className="msg-icon" aria-hidden="true">✓</span>
              <span>{reviewSuccess}</span>
            </div>
          )}

          {/* Form Actions */}
          <div className="review-form-actions">
            <button
              type="submit"
              className="submit-review-btn"
              disabled={formDisabled || !reviewStatus}
            >
              {reviewLoading ? (
                <>
                  <span className="btn-spinner" aria-hidden="true"></span>
                  Submitting Review...
                </>
              ) : (
                'Submit Review Decision'
              )}
            </button>
          </div>
        </form>
      ) : isFailed ? (
        <div className="review-failed-notice" role="status">
          <span className="info-icon" aria-hidden="true">⚠️</span>
          <span>Human review is unavailable because this investigation failed to complete.</span>
        </div>
      ) : (
        <div className="review-in-progress-notice" role="status">
          <span className="info-icon" aria-hidden="true">ℹ️</span>
          <span>Human review becomes available after the investigation completes.</span>
        </div>
      )}

      {/* Persistent Audit History Display */}
      <div className="review-audit-history">
        <div className="history-header">
          <h4>Human Audit History</h4>
          <span className="review-count-pill">
            Review Count: {currentReviewCount}
          </span>
        </div>

        {currentLatestReview ? (
          <div className="latest-review-card">
            <div className="audit-card-top">
              <div className="audit-status-group">
                <span className="audit-label">Latest Review:</span>
                <span className={`audit-badge badge-${currentLatestReview.review_status.toLowerCase()}`}>
                  {currentLatestReview.review_status}
                </span>
              </div>
              <span className="audit-timestamp">
                {new Date(currentLatestReview.reviewed_at).toLocaleString()}
              </span>
            </div>

            <div className="audit-meta-row">
              <span className="meta-label">Reviewer ID:</span>
              <span className="meta-val">{currentLatestReview.reviewer_id}</span>
            </div>

            {currentLatestReview.review_notes && (
              <div className="audit-notes-box">
                <span className="meta-label">Notes / Rationale:</span>
                <p className="notes-text">{currentLatestReview.review_notes}</p>
              </div>
            )}
          </div>
        ) : (
          <p className="no-reviews-text">No human review decision recorded yet.</p>
        )}
      </div>
    </div>
  );
}
