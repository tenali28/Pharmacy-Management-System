# Quality Gates

These gates apply to every milestone. Passing a test suite is evidence for the tested behavior, not proof that the entire system is defect-free.

## Before implementation
- [ ] Current baseline commit and tree recorded.
- [ ] Existing application and SQL scripts inspected in full.
- [ ] Development database is separate from production.
- [ ] Secrets and deployment configuration are not copied into source control.
- [ ] Migration and rollback approach reviewed.

## For each feature
- [ ] Domain invariants documented.
- [ ] Server-side validation implemented.
- [ ] Authorization enforced on the server.
- [ ] Transaction boundary and rollback behavior defined.
- [ ] Database constraints added where appropriate.
- [ ] Unit tests cover normal, invalid, and boundary cases.
- [ ] Integration tests cover persistence and transaction behavior.
- [ ] Concurrency tests added for stock-changing operations.
- [ ] Audit and structured logging requirements addressed.
- [ ] User-facing success, empty, and error states implemented.
- [ ] Documentation and demo instructions updated.

## Before release
- [ ] Clean database migration succeeds.
- [ ] Upgrade migration succeeds against a sanitized copy of the previous schema.
- [ ] Backup and restore procedure rehearsed.
- [ ] Automated test suite passes.
- [ ] Static analysis, formatting, and dependency checks pass.
- [ ] Authentication, authorization, CSRF, and session settings reviewed.
- [ ] No secrets or real customer data are committed.
- [ ] Critical workflows pass end-to-end smoke tests.
- [ ] Deployment health checks and rollback plan verified.
- [ ] README claims match implemented and tested behavior.

## Release evidence
For each release, record:
- commit SHA;
- migration revision;
- test commands and results;
- deployment target and smoke-test results;
- known limitations and rollback instructions.
