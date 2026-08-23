# Northwind Cloud — Security and Data-Handling FAQ

_Last reviewed: January 2025 · For customers, prospects, and security reviewers_

This FAQ answers common questions about how Northwind Cloud protects customer data,
where that data lives, and how customers can control it. Northwind Cloud is a B2B
SaaS workflow-automation platform, and security is treated as a shared
responsibility between Northwind Cloud and its customers.

## Where is customer data stored?

**Customer data is stored at rest in Amazon Web Services (AWS) data centers in the
US East (N. Virginia) region.** All primary application data, including workflow
definitions, run history, and uploaded files, resides in that region. Encrypted
backups are replicated to a second AWS region within the United States for disaster
recovery. Northwind Cloud does not store customer data outside the United States. A
customer with a data-residency requirement for another region should contact the
security team before purchase, because non-US residency is handled only through a
custom agreement.

## How is data encrypted?

Northwind Cloud encrypts customer data both in transit and at rest.

- **In transit.** All connections to the application and API use TLS 1.2 or higher.
  Plaintext HTTP requests are redirected to HTTPS. Internal service-to-service
  traffic within the platform is also encrypted.
- **At rest.** Data at rest is encrypted using AES-256. Encryption keys are managed
  through AWS Key Management Service (KMS), and keys are rotated on a regular
  schedule. Database volumes, object storage, and backups are all encrypted.

## Who can access customer data?

Access to production systems is restricted to a small number of authorized
Northwind Cloud engineers who require it to operate the service. Access follows the
principle of least privilege, requires multi-factor authentication, and is logged.
Northwind Cloud personnel do not view the contents of customer workflows except
when necessary to resolve a support request the customer has opened, or when
required to investigate a security incident. Customers control which of their own
users can access their account through role-based permissions.

## How does Northwind Cloud handle authentication?

Customers can sign in with email and password protected by strong password rules,
and multi-factor authentication (MFA) can be enforced for all users in an account.
Single sign-on (SSO) through SAML 2.0 is available on the Enterprise plan, allowing
customers to manage access through their own identity provider. Session tokens
expire after a period of inactivity, and administrators can revoke sessions from the
account security settings.

## What certifications and audits does Northwind Cloud maintain?

Northwind Cloud undergoes an annual independent SOC 2 Type II examination covering
security, availability, and confidentiality. A copy of the current SOC 2 report is
available under a non-disclosure agreement on request. The platform is designed to
support customers with GDPR obligations, and a Data Processing Addendum (DPA) is
available for customers who need one. Northwind Cloud does not claim any specific
healthcare compliance certifications; customers with regulated healthcare workloads
should discuss their requirements with the security team before storing regulated
data on the platform.

## How is data isolated between customers?

Northwind Cloud is a multi-tenant platform. Each customer's data is logically
isolated using a tenant identifier that is enforced at every layer of the
application, so one customer can never query or access another customer's data.
Backups are segmented by tenant, and exports only ever include the requesting
customer's data.

## What happens to data when a customer leaves?

When a subscription ends, customer data is retained for 60 days to allow the
customer to export it or to reactivate. After 60 days, the data is scheduled for
permanent deletion from primary systems, and it is removed from encrypted backups
as those backups age out of the retention window, within a further 30 days.
Customers may request expedited deletion by contacting the security team, and a
deletion confirmation is provided on request.

## Can customers export their own data?

Yes. Account administrators can export workflow definitions, run history, and
uploaded files at any time from the account settings. Exports are provided in open
formats such as JSON and CSV so that data remains portable. There is no charge for
exporting data, and exports are available even while an account is suspended for
non-payment.

## How does Northwind Cloud handle security incidents?

Northwind Cloud maintains a documented incident-response process. If a security
incident affects customer data, affected customers are notified without undue delay
and provided with the information needed to assess the impact. Northwind Cloud
performs regular vulnerability scanning and engages third parties for periodic
penetration testing, and it remediates findings according to their severity.

## How can I report a vulnerability?

Security researchers and customers can report suspected vulnerabilities by emailing
security@northwindcloud.example. Northwind Cloud acknowledges reports promptly and
works with the reporter to validate and remediate confirmed issues. Please do not
perform testing that could degrade the service for other customers.

## Where can I learn more?

Customers who need deeper detail, such as the current SOC 2 report, the DPA, a
security questionnaire response, or a discussion of data residency, can contact the
security team at security@northwindcloud.example.
