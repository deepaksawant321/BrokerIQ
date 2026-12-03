# API Documentation

Interactive docs: run the API and open `/docs` (Swagger) or `/openapi.json`. Auth: `POST /api/auth/login` → Bearer token.

| Method | Path | Summary |
|---|---|---|
| POST | `/api/activation/run` | Run Pipeline |
| POST | `/api/activation/track` | Track |
| GET | `/api/advisor/customer/{cid}/360` | Customer 360 |
| POST | `/api/advisor/customer/{cid}/follow-up-draft` | Draft |
| POST | `/api/advisor/customer/{cid}/meeting-summary` | Meeting Summary |
| POST | `/api/advisor/customer/{cid}/suggestions` | Suggestions |
| GET | `/api/advisor/messaging` | Messaging Info |
| POST | `/api/advisor/query` | Query |
| GET | `/api/advisor/recommendations` | Recommendations |
| POST | `/api/advisor/recommendations/{rid}/decision` | Decide |
| POST | `/api/advisor/recommendations/{rid}/send` | Send |
| GET | `/api/advisors/performance` | Performance |
| GET | `/api/ai/drift` | Drift Reports |
| POST | `/api/ai/drift/check` | Drift Check |
| GET | `/api/ai/models` | Ai Models |
| GET | `/api/ai/usage` | Ai Usage |
| GET | `/api/alerts` | Alerts |
| POST | `/api/alerts/{aid}/review` | Review |
| GET | `/api/audit-logs` | Audit Logs |
| POST | `/api/auth/login` | Login |
| POST | `/api/auth/logout` | Logout |
| GET | `/api/auth/me` | Me |
| POST | `/api/auth/refresh` | Refresh |
| GET | `/api/calls` | Calls |
| POST | `/api/calls/upload` | Upload Call |
| GET | `/api/calls/{call_id}` | Call Detail |
| DELETE | `/api/calls/{call_id}` | Delete Call |
| GET | `/api/calls/{call_id}/transcript` | Transcript |
| GET | `/api/campaigns` | Campaigns |
| POST | `/api/campaigns` | Create Campaign |
| POST | `/api/campaigns/{cid}/launch` | Launch |
| GET | `/api/campaigns/{cid}/results` | Results |
| GET | `/api/compliance/rules` | Rules |
| POST | `/api/compliance/rules` | Add Rule |
| POST | `/api/compliance/rules/{rid}/approve` | Approve Rule |
| GET | `/api/compliance/stats` | Compliance Stats |
| GET | `/api/config` | Get Config |
| PUT | `/api/config/{key}` | Set Config |
| GET | `/api/customers` | Customers |
| GET | `/api/customers/{cid}` | Customer |
| GET | `/api/dashboard/executive` | Executive |
| GET | `/api/dashboard/trends` | Trends |
| GET | `/api/dormant` | Dormant |
| GET | `/api/events` | Events |
| GET | `/api/health` | Health |
| GET | `/api/jobs/{job_id}` | Job Status |
| GET | `/api/knowledge` | Knowledge |
| POST | `/api/knowledge` | Add Doc |
| POST | `/api/knowledge/{did}/approve` | Approve Doc |
| GET | `/api/notifications` | Notifications |
| POST | `/api/notifications/{nid}/read` | Read Notification |
| GET | `/api/segments/summary` | Segments Summary |
| GET | `/api/users` | List Users |
| POST | `/api/users` | Create User |
| PATCH | `/api/users/{uid}/active` | Set Active |
