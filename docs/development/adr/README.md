# Architecture Decision Records

Architecture Decision Records (ADRs) explain why WebHDP is shaped the way it is. They are short, durable notes for contributors who need context before changing a contract.

## Index

| ADR | Decision | Status |
|---|---|---|
| [Upload, scan and submit](0001-upload-scan-submit-lifecycle.md) | Upload stops at `scanned`. Submit owns first record creation. | Accepted |
| [HDPC session state](0002-hdpc-session-state.md) | `.hdpc` files hold canonical session project state. | Accepted |
| [Route and service boundaries](0003-route-service-layering.md) | Services own business rules. | Accepted |
| [Inline task execution](0004-inline-celery-mode.md) | Inline task mode supports local and constrained deployments. | Accepted |
| [Generated API contract](0005-generated-api-contract.md) | The Flask route map generates the OpenAPI route inventory. | Accepted |

## ADR Template

```markdown
# ADR N: Title

Status: Proposed | Accepted | Superseded

## Context

What problem or constraint forced a decision?

## Decision

What did we decide?

## Consequences

What becomes easier, harder, or constrained by this choice?
```
