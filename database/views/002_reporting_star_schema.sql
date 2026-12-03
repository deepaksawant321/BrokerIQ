-- BrokerIQ reporting star schema (T-SQL, SQL Server 2019+). Power BI connects to schema [rpt] ONLY.
-- NOTE: authored for SQL Server; the automated tests run on SQLite, so this file is NOT covered by tests yet
-- (tracked in docs/IMPLEMENTATION_TRACKER.md). PII (name/email/phone) is deliberately excluded from every view.
IF SCHEMA_ID('rpt') IS NULL EXEC('CREATE SCHEMA rpt');
GO
CREATE OR ALTER VIEW rpt.DimDate AS
WITH n AS (SELECT TOP (1500) ROW_NUMBER() OVER (ORDER BY (SELECT 1)) - 1 AS i FROM sys.all_objects a CROSS JOIN sys.all_objects b)
SELECT CONVERT(INT, FORMAT(d, 'yyyyMMdd')) AS DateKey, d AS [Date], YEAR(d) AS [Year], MONTH(d) AS MonthNo,
       FORMAT(d, 'MMM yyyy') AS MonthLabel, DATEPART(QUARTER, d) AS Quarter, DATENAME(WEEKDAY, d) AS WeekdayName
FROM (SELECT DATEADD(DAY, i, DATEADD(DAY, -1100, CAST(GETDATE() AS DATE))) AS d FROM n) x;
GO
CREATE OR ALTER VIEW rpt.DimCustomer AS
SELECT c.id AS CustomerKey, c.client_code AS ClientCode, c.city AS City, c.age_band AS AgeBand, c.risk_profile AS RiskProfile,
       c.status AS CustomerStatus, c.onboarded_on AS OnboardedOn, c.consent_marketing AS ConsentMarketing, c.pref_channel AS PreferredChannel,
       s.rfm_segment AS RfmSegment, s.dormancy_status AS DormancyStatus, s.recency_days AS RecencyDays
FROM dbo.Customers c
LEFT JOIN dbo.CustomerSegments s ON s.customer_id = c.id AND s.is_current = 1;
GO
CREATE OR ALTER VIEW rpt.DimAdvisor AS
SELECT a.id AS AdvisorKey, a.code AS AdvisorCode, a.full_name AS AdvisorName, a.branch AS Branch, mgr.full_name AS ManagerName
FROM dbo.Advisors a LEFT JOIN dbo.Advisors mgr ON mgr.id = a.manager_id;
GO
CREATE OR ALTER VIEW rpt.DimCampaign AS
SELECT id AS CampaignKey, name AS CampaignName, channel AS Channel, status AS CampaignStatus, start_date AS StartDate,
       cost_per_contact AS CostPerContact, fixed_cost AS FixedCost
FROM dbo.Campaigns;
GO
CREATE OR ALTER VIEW rpt.DimRiskCategory AS
SELECT DISTINCT risk_category AS RiskCategory FROM dbo.ComplianceAlerts;
GO
CREATE OR ALTER VIEW rpt.FactTransactions AS
SELECT t.id AS TransactionKey, CONVERT(INT, FORMAT(t.traded_on,'yyyyMMdd')) AS DateKey, t.customer_id AS CustomerKey,
       rm.advisor_id AS AdvisorKey, t.turnover AS Turnover, t.brokerage AS Brokerage
FROM dbo.Transactions t
LEFT JOIN dbo.RelationshipManagers rm ON rm.customer_id = t.customer_id AND rm.is_current = 1;
GO
CREATE OR ALTER VIEW rpt.FactCustomerSnapshot AS   -- one row per customer (current); ValueKind makes predicted explicit
SELECT p.customer_id AS CustomerKey, CONVERT(INT, FORMAT(p.as_of,'yyyyMMdd')) AS DateKey,
       p.reactivation_prob AS ReactivationProbability, p.priority_score AS PriorityScore, p.clv_estimate AS ClvEstimate,
       p.reactivation_prob * p.clv_estimate AS ExpectedValue, p.value_kind AS ValueKind
FROM dbo.CustomerPredictions p WHERE p.is_current = 1;
GO
CREATE OR ALTER VIEW rpt.FactCampaignTarget AS
SELECT ct.id AS TargetKey, ct.campaign_id AS CampaignKey, ct.customer_id AS CustomerKey, ct.advisor_id AS AdvisorKey,
       CONVERT(INT, FORMAT(ct.contacted_on,'yyyyMMdd')) AS DateKey, CAST(ct.is_control AS INT) AS IsControl,
       CASE WHEN ct.status = 'reactivated' THEN 1 ELSE 0 END AS IsReactivated,
       ISNULL(r.post_brokerage, 0) AS PostBrokerage,
       (SELECT value FROM dbo.SystemConfig WHERE [key] = 'data_mode') AS DataMode   -- 'synthetic_demo' => treat as SIMULATED
FROM dbo.CampaignTargets ct
LEFT JOIN dbo.CampaignResponses r ON r.target_id = ct.id AND r.response_type = 'reactivated';
GO
CREATE OR ALTER VIEW rpt.FactCall AS
SELECT c.id AS CallKey, CONVERT(INT, FORMAT(c.started_at,'yyyyMMdd')) AS DateKey, c.customer_id AS CustomerKey, c.advisor_id AS AdvisorKey,
       c.duration_sec AS DurationSec, a.quality_score AS QualityScore, a.overall_risk AS OverallRisk, a.sentiment AS Sentiment,
       a.is_mock AS IsMockAnalysis,
       (SELECT COUNT(*) FROM dbo.ComplianceAlerts x WHERE x.call_id = c.id) AS AlertCount
FROM dbo.Calls c LEFT JOIN dbo.CallAnalysis a ON a.call_id = c.id WHERE c.deleted_at IS NULL;
GO
CREATE OR ALTER VIEW rpt.FactComplianceAlert AS   -- NO transcript excerpt: speech content stays out of BI
SELECT id AS AlertKey, call_id AS CallKey, CONVERT(INT, FORMAT(detected_at,'yyyyMMdd')) AS DateKey, risk_category AS RiskCategory,
       severity AS Severity, detection_source AS DetectionSource, review_status AS ReviewStatus, validation_status AS ValidationStatus,
       CASE WHEN review_status = 'false_positive' THEN 1 ELSE 0 END AS IsFalsePositive,
       CASE WHEN review_status <> 'pending' THEN 1 ELSE 0 END AS IsReviewed
FROM dbo.ComplianceAlerts;
GO
CREATE OR ALTER VIEW rpt.FactAdvisorActivity AS
SELECT i.id AS ActivityKey, CONVERT(INT, FORMAT(i.occurred_at,'yyyyMMdd')) AS DateKey, i.advisor_id AS AdvisorKey, i.customer_id AS CustomerKey,
       i.channel AS Channel, CASE WHEN i.call_id IS NOT NULL THEN 1 ELSE 0 END AS IsCall
FROM dbo.CustomerInteractions i;
GO
CREATE OR ALTER VIEW rpt.FactAiUsage AS
SELECT id AS UsageKey, CONVERT(INT, FORMAT(at,'yyyyMMdd')) AS DateKey, module AS Module, provider AS Provider, is_mock AS IsMock,
       prompt_tokens AS PromptTokens, completion_tokens AS CompletionTokens, cost_usd AS CostUsd, latency_ms AS LatencyMs, blocked AS Blocked
FROM dbo.AIUsageLogs;
GO
