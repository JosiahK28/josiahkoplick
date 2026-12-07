-- Email list for josiahkoplick.com. Double opt-in: a row is 'pending' until the
-- reader follows the link in the confirmation email.
CREATE TABLE subscribers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed', 'unsubscribed')),
  confirm_token_hash TEXT,          -- SHA-256 (hex) of the emailed confirm token
  confirm_expires_at INTEGER,       -- unix seconds
  confirm_sent_at INTEGER,          -- unix seconds, to avoid re-sending in a rush
  unsub_token TEXT NOT NULL UNIQUE, -- stable per subscriber, used in every unsubscribe link
  source TEXT NOT NULL DEFAULT '',  -- page the form was on, or 'substack-import'
  created_at INTEGER NOT NULL,
  confirmed_at INTEGER,
  unsubscribed_at INTEGER,
  consent_text TEXT NOT NULL DEFAULT '' -- the exact sentence the reader agreed to (Spam Act 2003 record)
);
CREATE INDEX idx_subscribers_status ON subscribers (status);
CREATE INDEX idx_subscribers_confirm_token ON subscribers (confirm_token_hash);

-- One row per essay mailed, so an essay cannot be sent twice.
CREATE TABLE sends (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT NOT NULL UNIQUE,
  subject TEXT NOT NULL,
  sent_at INTEGER NOT NULL,
  recipient_count INTEGER NOT NULL
);

-- Light abuse limit: counts per salted hash of the IP per hour. Raw IPs are never stored.
CREATE TABLE rate_limits (
  key TEXT NOT NULL,
  window INTEGER NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (key, window)
);
