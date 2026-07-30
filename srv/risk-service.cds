using trustsphere.risk as db from '../db/schema';

service RiskService @(path: '/risk') {

  // Full CRUD exposed for the demo (no auth wired — this is a prototype).
  // The UI only ever uses READ + UPDATE (status/analyst/decidedAt written
  // back by the Escalate / Review / Clear buttons).
  entity Transactions as projection on db.Transactions;
}
