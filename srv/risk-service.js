const cds = require('@sap/cds');

module.exports = cds.service.impl(async function () {
  const { Transactions } = this.entities;

  // Whenever the app PATCHes `status` (Escalate / Review / Clear),
  // stamp the decision timestamp server-side so the audit trail is trustworthy
  // (never trust a client-supplied timestamp for an audit record).
  this.before('UPDATE', Transactions, (req) => {
    if (req.data && req.data.status) {
      req.data.decidedAt = new Date().toISOString();
    }
  });
});
