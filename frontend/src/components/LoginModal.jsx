import React, { useState } from 'react';

export function LoginModal({ isOpen, onClose, onLogin, initialError = null }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(initialError);

  if (!isOpen) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    const cleanEmail = email.trim();
    if (!cleanEmail) {
      setError('Email address is required.');
      return;
    }
    if (!password) {
      setError('Password is required.');
      return;
    }

    setLoading(true);
    setError(null);

    try {
      await onLogin(cleanEmail, password);
      if (onClose) onClose();
    } catch (err) {
      const msg = err.detail || err.message || 'Authentication failed. Please check credentials or backend status.';
      setError(msg);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-modal-overlay" role="dialog" aria-modal="true" aria-labelledby="login-title">
      <div className="login-modal-card">
        {/* Header */}
        <div className="login-header">
          <div className="login-brand">
            <div className="brand-mark" aria-hidden="true" />
            <span className="brand-title">VERIDEX</span>
          </div>
          <h2 id="login-title" className="login-heading">Sign In to Decision Intelligence</h2>
          <p className="login-subheading">
            Enterprise role-based access for verifiable AI decision analysis.
          </p>
        </div>

        {/* Error Notice */}
        {error && (
          <div className="login-error-banner" role="alert">
            <span className="error-icon" aria-hidden="true">⚠️</span>
            <span>{error}</span>
          </div>
        )}

        {/* Login Form */}
        <form onSubmit={handleSubmit} className="login-form">
          <div className="form-group">
            <label htmlFor="login-email" className="form-label">
              Enterprise Email
            </label>
            <input
              id="login-email"
              type="email"
              className="form-input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@example.com"
              disabled={loading}
              autoComplete="username"
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="login-password" className="form-label">
              Password
            </label>
            <input
              id="login-password"
              type="password"
              className="form-input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••••••"
              disabled={loading}
              autoComplete="current-password"
              required
            />
          </div>

          {/* Submit Button */}
          <div className="login-actions">
            <button
              type="submit"
              className="btn btn-primary btn-block"
              disabled={loading}
            >
              {loading ? (
                <span className="btn-loading-content">
                  <span className="btn-spinner" aria-hidden="true"></span>
                  <span>Signing In...</span>
                </span>
              ) : (
                <span>Sign In to VERIDEX →</span>
              )}
            </button>
          </div>
        </form>

        <div className="login-footer">
          <small>Traceable Evidence • Deterministic Calculations • Human Decisions</small>
        </div>
      </div>
    </div>
  );
}

export default LoginModal;

