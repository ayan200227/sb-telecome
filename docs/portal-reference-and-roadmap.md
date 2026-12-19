# ISP customer and operator portal reference — SB TELECOME

## Research boundary

This is an independent feature study, not a copy of another ISP's private software. Publicly indexed material identifies Swapno Network Ltd as an ISP in Sylhet and lists public broadband, corporate connectivity, hotspot and related services. ISPAB has a public member record for the company; APNIC also lists network resources registered to Swapno Network Limited. These sources do not expose a verifiable customer-login demo or the internal billing/operations portal. Do not treat a marketing page, directory listing, or guessed URL as a portal demo.

Reference sources:
- ISPAB member profile: https://ispab.org/member/swapno-network-ltd
- APNIC WHOIS: https://wq.apnic.net/apnic-bin/whois.pl?searchtext=SWAPNO-BD
- Public service and package directory: https://bdix.app/isp/swapno-network-ltd
- Company website: https://swapnonetwork.net/

Public directory details and package prices can be stale; verify with the ISP before using them as market facts. This project must use SB TELECOME's own branding, workflows and customer data.

## Portal experience to build

### Public website
- Bangla-first responsive homepage with service areas, package comparison, coverage enquiry and support contacts.
- Clear separate entry points for customer login, reseller login and operator registration.
- Accessible language toggle (Bangla/English), readable mobile layout and low-bandwidth assets.

### Customer self-care
- Phone/email login, account profile and service status.
- Current package, speed, expiry, usage and connected-session view.
- Invoice history, due amount, payment status and downloadable Bangla receipt.
- Package upgrade/request, connection relocation request and support tickets.
- Payment checkout for bKash, Nagad, Rocket, upay, provider/acquirer-supported Bangla QR, cards and bank channels.
- Payment success must only follow provider-side verification; screenshots and client-entered transaction IDs remain pending.

### Operator / NOC dashboard
- Tenant-scoped customer, subscriber, package, invoice and collection records.
- PPPoE/Hotspot subscriber lifecycle, active sessions, disconnect and suspend actions.
- Router inventory, health/latency/uptime, interface/traffic graphs and safe command audit trail.
- Billing runs, due lists, reminders, payment reconciliation and revenue reports.
- Support queue, technician assignment, field visit status and customer notifications.

### Reseller / branch portal
- Restricted customer creation and package assignment within an assigned branch.
- Commission ledger, collection reconciliation and printable receipts.
- No access to other branches or platform-wide administration.

### Platform administration
- Approve/suspend ISP tenants, manage roles and plan limits.
- Tenant isolation, audit events, MFA for privileged users, backup/restore status and security alerts.

## Current repository reality

The current frontend is a minimal Bangla registration/login page and platform-admin view for tenant approval, hotspot-plan creation and voucher issuance. The API currently has authentication, tenant registration/approval, a global admin hotspot plan/voucher API and a generic payment-intent scaffold. It does **not** yet provide customer self-care, reseller roles, tenant-scoped billing, PPPoE/RADIUS/MikroTik control, usage accounting, support tickets, live payment provider adapters or a complete NOC dashboard.

A routing defect was fixed in this branch: Caddy now proxies `/payments*` to the API, alongside the other API routes. That makes existing payment API paths routable; it does not activate live payment processing.

## Safe implementation order

1. Complete tenant isolation first: every customer, router, plan, voucher, invoice, payment and report must be scoped to a tenant and checked server-side.
2. Add subscriber/customer models and lifecycle with audit events.
3. Add router adapter abstraction; start with read-only RouterOS/OpenWrt health and session sync, then add explicitly authorized provisioning actions.
4. Add invoices, recurring billing, due reminders and receipt generation.
5. Add official provider adapters one by one using merchant sandbox credentials, provider-side transaction verification, idempotency and reconciliation.
6. Add customer, reseller, operator and NOC screens against real permission-checked APIs.
7. Run migrations, automated tests, security review, restore drills and staged acceptance testing before production.

## Release gates

- Never expose router credentials, provider secrets, customer passwords or payment PIN/OTP in the browser.
- No cross-tenant data access in API tests.
- No automatic internet activation until the payment is provider-verified and the subscriber/router operation succeeds.
- No router write action without authenticated device communication, role checks, audit record and rollback strategy.
- Do not claim 100% security or production readiness; publish only features that have passed integration tests.
