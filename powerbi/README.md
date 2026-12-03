# BrokerIQ Power BI model

**Source:** SQL Server schema `rpt` (`database/views/002_reporting_star_schema.sql`). Import mode, daily refresh.
**Status:** views validated on SQL Server 2025 (created, row counts and sums reconciled to source, no PII); DAX authored but **not yet opened in Power BI Desktop** (tracker PBI-2..3).
No `.pbix` is shipped - build it from this spec (≈30 min).

## Star schema
Dimensions: `DimDate`, `DimCustomer` (no PII), `DimAdvisor`, `DimCampaign`, `DimRiskCategory`.
Facts: `FactTransactions`, `FactCustomerSnapshot`, `FactCampaignTarget`, `FactCall`, `FactComplianceAlert`, `FactAdvisorActivity`, `FactAiUsage`.

## Relationships (all many-to-one, single direction, dim -> fact)
| Fact | Key | Dimension |
|---|---|---|
| every fact | DateKey | DimDate[DateKey] |
| FactTransactions, FactCustomerSnapshot, FactCampaignTarget, FactCall, FactAdvisorActivity | CustomerKey | DimCustomer[CustomerKey] |
| FactTransactions, FactCampaignTarget, FactCall, FactAdvisorActivity | AdvisorKey | DimAdvisor[AdvisorKey] |
| FactCampaignTarget | CampaignKey | DimCampaign[CampaignKey] |
| FactComplianceAlert | RiskCategory | DimRiskCategory[RiskCategory] |

## Dashboards (pages)
1. **Customer Activation** - Dormant/At-risk KPIs, RFM segment treemap, dormancy by city/age band, reactivation potential (badge: PREDICTED), top-priority table.
2. **Speech Analytics** - calls analysed, alert trend by category/severity, review completion, false-positive rate, quality score by advisor. Badge: "Potential risks - human review required".
3. **Advisor Productivity** - interactions, calls, reactivations (SIMULATED while `DataMode = synthetic_demo`), call quality.
4. **Executive BI** - one page: customers, calls, advisors, campaign conversion / uplift / cost. Every card carries an Actual / Predicted / Simulated badge.

## Governance
* Row-level security: role `RM` filtering `DimAdvisor[AdvisorCode]` to the signed-in user's advisor; role `Compliance` unrestricted on alert facts.
* Transcript text and PII never enter the model (excluded at view level).
