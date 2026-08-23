# Northwind Cloud — Service Level Agreement (SLA)

_Effective January 2025 · Governs availability and support commitments for paid plans_

## Purpose

This Service Level Agreement (SLA) describes the availability commitments Northwind
Cloud makes for its workflow-automation platform, how availability is measured, and
the service credits customers may claim if a commitment is not met. This SLA applies
to customers on a paid plan (Starter, Growth, or Enterprise) with an account in good
standing. Free trials and accounts in a past-due state are excluded.

## Definitions

- **Monthly Uptime Percentage.** The total number of minutes in a calendar month
  minus the number of minutes of Downtime during that month, divided by the total
  number of minutes in that month, expressed as a percentage.
- **Downtime.** A period during which the core Northwind Cloud application is
  unavailable to a customer, excluding Scheduled Maintenance and Exclusions defined
  below. Availability is measured by Northwind Cloud's external monitoring probes.
- **Scheduled Maintenance.** Planned maintenance windows announced at least 72 hours
  in advance through the status page at status.northwindcloud.example.
- **Service Credit.** A credit applied to a future invoice, calculated as a
  percentage of the monthly fee for the affected plan.

## Availability Commitments by Plan

Northwind Cloud commits to the following Monthly Uptime Percentage targets. Plan
names correspond to the tiers on the order form; exact plan prices are defined in
the billing portal and the order form, not in this SLA.

| Plan | Monthly Uptime Commitment |
| --- | --- |
| Starter | 99.5% |
| Growth | 99.9% |
| Enterprise | 99.95% |

**The Enterprise plan guarantees 99.95% uptime** measured as a Monthly Uptime
Percentage. The Growth plan guarantees 99.9% uptime, and the Starter plan
guarantees 99.5% uptime. These commitments are evaluated independently for each
calendar month.

## Service Credits

If Northwind Cloud fails to meet the Monthly Uptime Commitment for a customer's
plan in a given calendar month, the customer may request Service Credits according
to the table below. Service Credits are the customer's sole and exclusive remedy for
any failure to meet the SLA.

| Monthly Uptime Percentage achieved | Service Credit (percentage of monthly fee) |
| --- | --- |
| Below the commitment but at or above 99.0% | 10% |
| Below 99.0% but at or above 95.0% | 25% |
| Below 95.0% | 50% |

For annual customers, the "monthly fee" used to compute a Service Credit is the
annual fee divided by twelve. Service Credits are applied to a future invoice and
are not paid as cash refunds.

## Claiming a Service Credit

To receive a Service Credit, the account billing contact must submit a claim within
30 days of the end of the affected month. The claim must be filed from the billing
portal and include the dates and times of the observed unavailability. Northwind
Cloud reviews the claim against its monitoring records and responds within ten
business days. If the claim is approved, the Service Credit is applied to the next
invoice.

## Exclusions

The availability commitment does not apply to Downtime caused by any of the
following:

- Scheduled Maintenance announced at least 72 hours in advance.
- Emergency maintenance required to address a security vulnerability, announced as
  early as reasonably practicable.
- Factors outside Northwind Cloud's reasonable control, including failures of
  public internet infrastructure, denial-of-service attacks, or force majeure
  events.
- Customer-side issues such as misconfigured integrations, exhausted API quotas, or
  the customer's own network problems.
- Use of the service in a manner that violates the acceptable use policy.
- Suspension of an account for non-payment as described in the billing policy.

## Support Response Targets

While detailed escalation procedures are described in the support escalation guide,
this SLA sets the following initial response-time targets by plan for support
requests submitted through official channels:

| Plan | Severity 1 (critical) | Severity 2 (major) | Severity 3 (minor) |
| --- | --- | --- | --- |
| Starter | 8 business hours | 1 business day | 2 business days |
| Growth | 2 business hours | 8 business hours | 1 business day |
| Enterprise | 30 minutes, 24x7 | 4 hours, 24x7 | 1 business day |

Response-time targets refer to the time to first meaningful response, not to full
resolution. Enterprise Severity 1 coverage is available around the clock, every day
of the year.

## Status Communication

Northwind Cloud maintains a public status page at status.northwindcloud.example
that reports current system health, active incidents, and the schedule of upcoming
maintenance. Customers may subscribe to status notifications by email or webhook.
During an active incident, updates are posted at least every 60 minutes until the
incident is resolved.

## Changes to This SLA

Northwind Cloud may revise this SLA. Any change that reduces a customer's
availability commitment during a paid term takes effect only at the next renewal.
Improvements to commitments may take effect immediately. The current version of the
SLA is always available in the billing portal and on the public documentation site.
