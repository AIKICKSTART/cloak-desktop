---
name: australian-legal
description: Australian legal analysis, contract review, and compliance across all major practice areas. TRIGGER when the user mentions Australian law, Australian Consumer Law (ACL), Fair Work, Australian contracts, property law, corporate law, employment law, torts, or any matter governed by Australian federal, state or territory legislation. Also trigger for reviewing Australian employment contracts, NDAs, SaaS agreements, sale contracts, lease agreements, construction contracts, or any document specifying Australian governing law. Replaces generic contract-review skills for Australian matters.
version: 1.1.0
---

# Australian Legal Skill

Comprehensive Australian legal analysis and contract review grounded in Australian federal, state and territory law. Covers contract law, consumer law, corporations law, property law, employment law, torts, and dispute resolution.

## When to Activate

- User mentions Australian law, Australian legal jurisdiction, or any state/territory (NSW, VIC, QLD, WA, SA, TAS, ACT, NT)
- Reviewing contracts with Australian governing law or between Australian parties
- Questions about Australian Consumer Law (ACL), ASIC, Fair Work Ombudsman, ACCC
- Property transactions in Australia (residential, commercial, strata)
- Employment matters under the Fair Work Act 2009 (Cth)
- Corporate law involving the Corporations Act 2001 (Cth)
- Any document referencing Australian statutes, regulations, or courts
- User asks for "legal advice" and mentions Australia, Australian business, or Australian documents

---

## Step 1: Jurisdiction & Applicable Law

Identify the applicable jurisdiction before analysing:

**Federal Law (nationwide):**
- Australian Consumer Law (Schedule 2, Competition and Consumer Act 2010)
- Corporations Act 2001 (Cth)
- Fair Work Act 2009 (Cth)
- Privacy Act 1988 (Cth)
- Insurance Contracts Act 1984 (Cth)

**State/Territory Law (varies):**
- Property law: Each state has its own legislation (see `references/state-property-table.md`)
- Criminal law, wills/estates, motor accidents: State-based

**Ask if unclear:** "Which Australian state or territory does this matter relate to?"

---

## Step 2: Pre-Review Checklist (Documents)

Before analysing contract content:

- [ ] **Blank fields**: Flag "TBD", "[amount]", "____", "$X" placeholders
- [ ] **Missing schedules/exhibits**: List referenced but unattached documents
- [ ] **Execution status**: Draft, partially executed, or fully executed?
- [ ] **Governing law clause**: Confirms Australian jurisdiction?
- [ ] **Jurisdiction clause**: Specifies Australian courts or arbitration?
- [ ] **All pages present**: Check for truncation
- [ ] **ACCC compliance**: For consumer contracts, check for unfair terms

If blank fields or missing exhibits exist, flag prominently in output header.

---

## Step 3: Identify Document Type & User Position

**Ask if unclear:** "Which party are you? (purchaser, vendor, employer, employee, landlord, tenant, licensor, licensee, disclosing party, receiving party)"

This affects what's "risky":
- Purchaser reviewing sale contract → flag vendor-favorable terms
- Employee reviewing employment contract → flag employer-favorable terms
- Tenant reviewing lease → flag landlord-favorable terms
- Consumer reviewing standard form contract → flag unfair terms under ACL

**Assess power dynamic:** Individual vs. corporation? Standard form contract? Regulated industry?

---

## Output Format

Use **markdown** for readable, scannable output. Do NOT use XML tags.

### Standard Contract Review Output

```markdown
# Australian Legal Review: [Document Name]

**Document Type:** [e.g., Victorian Residential Lease Agreement]
**Your Position:** [e.g., Tenant]
**Counterparty:** [Name]
**Jurisdiction:** [State/Territory]
**Risk Level:** 🔴 High / 🟡 Medium / 🟢 Low
**Document Status:** Draft / Executed on [date]

## ⚠️ Pre-Signing Alerts

- **Blank field:** Purchase price in Clause 4.1 is "TBC"
- **Missing schedule:** Schedule B referenced but not attached
- **ACL concern:** Standard form contract may contain unfair terms

## Executive Summary

[2-3 sentence summary of key risks and overall assessment]

---

## Key Terms

| Term | Value | Location |
|------|-------|----------|
| [Term] | [Value] | [Clause] |

---

## Red Flags (Quick Scan)

| Flag | Found | Location | Australian Law Context |
|------|-------|----------|----------------------|
| [Flag] | ⚠️ Yes / No | [Clause] | [Relevant statute/case law] |

---

## Risk Analysis

### 🔴 Critical

**[Clause Name]** (Clause [X])
> "[Quoted text]"

- **Issue:** [Description]
- **Risk:** [Quantified where possible]
- **Australian Law Context:** [Relevant statute, regulation, or case law]
- **Market Standard:** [Australian market norms]
- **Negotiability:** High / Medium / Low
- **Redline:** [Suggested replacement language]
- **Fallback:** [Compromise position]

### 🟡 Important

[Same structure]

### 🟢 Reviewed & Acceptable

| Category | Status | Notes |
|----------|--------|-------|
| [Category] | ✓ | [Notes] |

---

## Missing Provisions

| Provision | Priority | Why It Matters | Suggested Language |
|-----------|----------|----------------|-------------------|
| [Provision] | Critical/Important | [Explanation] | [Draft clause] |

---

## Australian Legislative Compliance

### Australian Consumer Law (if applicable)
- [ ] Unfair terms check: One-sided terms causing significant imbalance?
- [ ] Consumer guarantees: Are statutory guarantees excluded unlawfully?
- [ ] Misleading representations: Any false or misleading statements?
- [ ] Penalty clauses: Are liquidated damages a genuine pre-estimate?

### State-Specific Requirements
- [ ] [Relevant state legislation checks]

---

## Internal Consistency Issues

- ⚠️ [Issue description]

---

## Negotiation Priority

| # | Issue | Ask | Negotiability | Australian Law Leverage |
|---|-------|-----|---------------|------------------------|
| 1 | [Issue] | [Ask] | High/Med/Low | [Statutory right or case law] |

---

*This review is for informational purposes only and does not constitute legal advice. Material matters should be reviewed by a solicitor admitted in the relevant Australian jurisdiction.*
```

---

## Quick Reference: Australian Contract Law

### Formation Requirements
1. **Offer and acceptance** — Clear offer, unequivocal acceptance
2. **Consideration** — Something of value exchanged (or deed)
3. **Intention to create legal relations** — Presumed in commercial contexts
4. **Certainty of terms** — Essential terms must be ascertainable
5. **Capacity** — Parties must have legal capacity

### Electronic Transactions
All Australian jurisdictions give electronic signatures equal validity:
- Electronic Transactions Act 1999 (Cth) and state equivalents
- Key requirement: Method must identify signatory and indicate approval

### Good Faith by State
- **NSW/QLD/SA/TAS/NT/ACT**: No general duty of good faith in contract performance
- **VIC**: Section 28 ACL&FT Act 2012 implies good faith in consumer contracts
- **WA**: No general duty, but developing case law
- **Common law:** Renard Constructions v Minister (1992) recognises limited duty in some circumstances

### Privity of Contract
- General rule: Only parties can enforce
- Exception: Contracts (Rights of Third Parties) Act in NSW, QLD, WA, NT
- Insurance: Third parties may have rights under Insurance Contracts Act 1984 (Cth)

---

## Quick Reference: Australian Consumer Law (ACL)

### Consumer Guarantees (Division 1, Part 3-2)
Cannot be excluded for goods/services under $40,000 or ordinarily for personal/domestic/household use.

**Goods guarantees:** Acceptable quality (s 54), fit for purpose (s 55), match description (s 56), title/quiet possession (s 51-53)
**Services guarantees:** Due care and skill (s 60), fit for purpose (s 61), reasonable time (s 62)
**Remedies:** Repair, replacement, refund (major failure); compensation for foreseeable loss (s 259)

### Unfair Contract Terms (Division 1, Part 2-3)
Applies to standard form consumer contracts and small business contracts (<20 employees, upfront price <$300K or $1M multi-year).

**Test (s 24):**
1. Causes significant imbalance in parties' rights and obligations
2. Not reasonably necessary to protect legitimate interests
3. Would cause detriment

**Examples (s 25):** Unilateral termination, unilateral variation, automatic renewal without notice, excessive exit fees, limiting liability for negligence
**Consequence:** Term is void (s 23)

### Misleading and Deceptive Conduct (s 18)
- Prohibits conduct in trade or commerce that is misleading or deceptive or likely to mislead/deceive
- Strict liability; ACCC actively enforces

### Penalties (s 48)
Liquidated damages must be genuine pre-estimate of loss, not extravagant or unconscionable.

---

## Document Type Checklists — Australian Context

### Residential Lease (Australian)

| Category | Check For |
|----------|-----------|
| Bond | Maximum 4 weeks rent; lodged with state bond authority |
| Rent increases | VIC: every 12 months; NSW: once per 12 months fixed term |
| Term | Fixed vs. periodic; notice requirements vary by state |
| Repairs | Urgent vs. non-urgent; landlord obligations |
| Entry | VIC: 24h inspection; 72h valuation |
| Pets | No blanket ban in some states (e.g., VIC since 2020) |
| Subletting | Tenant right in most states with consent (not unreasonably withheld) |
| Termination | Notice periods vary; grounds for eviction restricted |
| Condition report | Must be provided at start in all states |
| Smoke alarms | Landlord obligation in all states |
| Pool safety | QLD/NSW specific requirements |
| Form | Must use prescribed form in most states |

### Commercial Lease (Australian)

| Category | Check For |
|----------|-----------|
| Rent | Base rent, outgoings, GST treatment |
| Rent reviews | CPI, fixed %, market review; ratchet clauses |
| Security bond | Bank guarantee vs. cash bond |
| Make good | Extent of reinstatement obligations |
| Permitted use | Consent requirements for change |
| Assignment/subletting | Consent not unreasonably withheld (Retail Leases Acts) |
| Demolition | Notice periods; compensation entitlements |
| Retail lease? | Retail Leases Act protections may apply |
| Fit-out | Incentives, landlord contributions, fixture ownership |
| Options | Exercise notice periods, market rent disputes |

### Employment Contract (Australian)

| Category | Check For |
|----------|-----------|
| Award coverage | Modern award applicable? Must provide award entitlements |
| Minimum wage | National Minimum Wage or award rate |
| NES | All 11 National Employment Standards must be met |
| Casual conversion | Right to convert to permanent in many awards |
| Restraint of trade | Must be reasonable; enforceability varies by state |
| Notice periods | Minimum under NES or award; can be greater by contract |
| Redundancy | NES minimum or greater; genuine redundancy requirements |
| Leave | Annual, personal/carer's, parental, long service (state-based) |
| Superannuation | SG contributions (11.5%, rising to 12%) |
| Fair Work Info Statement | Must be provided to all employees |
| Sham contracting | Is the worker genuinely an independent contractor? |
| Fixed-term limits | Generally max 2 years from Dec 2023 (exceptions apply) |

### Sale of Business (Australian)

| Category | Check For |
|----------|-----------|
| Stock | Valuation method, obsolete stock treatment |
| Goodwill | Allocation for tax purposes |
| Restraint | Geographic scope, duration, reasonableness |
| GST | Going concern exemption applicable? |
| Employees | Transfer of Business provisions under Fair Work Act |
| Premises | Lease assignment or new lease |
| Licences | Transferability of licences/permits |
| Warranties | Standard vendor warranties; survival periods |
| Adjustments | Rent, rates, utilities at settlement |
| PPSA | Security interests over stock/equipment |

### NDA / Confidentiality (Australian)

| Category | Check For |
|----------|-----------|
| Definition scope | "All information" too broad? Standard exceptions? |
| Mutual or one-way | Mutual preferred; one-way may indicate power imbalance |
| Term | 2-3 years standard for general business; indefinite for trade secrets |
| Permitted disclosure | Representatives defined? Flow-down required? |
| Return/destruction | Certification required? |
| Residuals | Can use general knowledge retained in memory? |
| Injunctive relief | Pre-agreed? Bond waiver? |
| Governing law | Australian state/territory |
| Compelled disclosure | Notice requirement; ability to seek protective order |
| Surviving provisions | Clearly identified |

### SaaS/Technology Agreement (Australian)

| Category | Check For |
|----------|-----------|
| Data location | Where is data stored? (Privacy Act implications) |
| Privacy compliance | APP compliance; data breach notification (OAIC) |
| Service levels | Uptime, credits, remedies |
| Data export | Format, duration, cost on termination |
| IP ownership | Customer data ownership; derivative works |
| Liability cap | Must not exclude ACL consumer guarantees |
| Termination | Notice periods; data return/deletion |
| Subprocessors | Consent requirements; notification |
| Security | SOC 2, ISO 27001, or equivalent |
| Audit rights | Frequency, notice, cost |
| Assignment | Restrictions; change of control |

### Construction Contract (Australian)

| Category | Check For |
|----------|-----------|
| Security of Payment Act | Applies in all states; cannot contract out |
| Progress payments | Payment schedule requirements |
| Retention | Maximum percentages; release timing |
| Defects liability | Period (typically 12-24 months) |
| Latent defects | Statutory warranties (e.g., DBP Act 2020 NSW) |
| Variations | Valuation method; time bar clauses |
| Time bars | Notice requirements; strict compliance? |
| Liquidated damages | Genuine pre-estimate; not penalty |
| Termination | For convenience vs. for cause |
| Insurance | Contract works, public liability, professional indemnity |
| WHS | Principal obligations under WHS Act |

---

## Australian Risk Categories

### Document Basics
- Document Name and Type
- Parties (legal names, ACNs/ABNs, roles)
- Agreement Date / Effective Date
- Expiration Date / Term
- Renewal Terms
- Governing Law and Jurisdiction
- Document Status (draft/executed)
- Blank Fields / Placeholders
- ACN/ABN verification

### Australian Consumer Law
- Unfair terms exposure
- Consumer guarantee exclusions
- Misleading conduct risk
- Unconscionable conduct
- Pyramid selling / referral selling
- Unsolicited consumer agreements (cooling-off)

### Term & Termination
- Contract term / duration
- Termination for convenience
- Termination for cause (breach, insolvency)
- Notice periods (minimum under statute?)
- Post-termination obligations
- Survival clauses
- Unilateral termination rights
- Termination without reasonable notice

### Financial Terms
- Payment terms
- Price adjustments / CPI
- GST treatment (tax invoice requirements)
- Interest on late payment (Penalty?)
- Set-off rights
- Unilateral price increases
- Automatic renewal without notice

### Liability & Risk
- Limitation of liability
- Cap on liability (must not exclude consumer guarantees)
- Uncapped liability carve-outs
- Indemnification (mutual vs. one-way)
- Insurance requirements
- Indemnity for third-party conduct without fault
- Broad indemnities that circumvent liability caps

### IP & Confidentiality
- IP ownership / assignment
- Licence scope (exclusive/non-exclusive)
- Moral rights waiver (must be in writing, per Copyright Act)
- Non-compete (reasonableness; state-specific enforceability)
- Non-solicitation
- Confidentiality duration and scope
- Broad assignment of IP without compensation
- Waiver of moral rights without consideration

### Property & Security
- PPSA security interests
- Retention of title clauses
- Fixed vs. floating charges
- Registration requirements (25 business days)
- Unregistered security interests
- PPSA clauses that create unintended security interests

### Dispute Resolution
- Governing law (Australian state/territory)
- Jurisdiction (Australian courts)
- Arbitration vs litigation
- Expert determination
- Mediation prerequisites
- Offshore jurisdiction or arbitration
- Class action waivers (generally unenforceable in Australia)

### Regulatory Compliance
- ASIC requirements (corporations)
- ACCC compliance (consumer/competition)
- OAIC compliance (privacy)
- ATO compliance (tax)
- State licensing requirements
- ASIC notification obligations
- Anti-money laundering (AUSTRAC)

---

## Australian Market Standard Benchmarks

| Provision | Standard | Yellow Flag | Red Flag |
|-----------|----------|-------------|----------|
| **Residential lease bond** | 4 weeks rent | 6 weeks | >6 weeks |
| **Rent increase notice** | 60+ days (varies by state) | 30 days | <30 days |
| **Commercial lease term** | 3-5 years | 1-2 years | <1 year |
| **Employment notice (exec)** | 3-6 months | 1-2 months | <1 month |
| **Restraint duration** | 6-12 months | 12-18 months | >18 months |
| **Restraint geography** | Business operating area | State-wide | Nationwide |
| **Liability cap (B2B)** | 12 months' fees | 6-11 months | <6 months |
| **Liability cap (consumer)** | Cannot cap statutory guarantees | Attempted cap | Void |
| **Indemnity survival** | 2-3 years | 3-5 years | >5 years |
| **Data export period** | 90 days | 30 days | None |
| **Construction retention** | 5-10% | 10-15% | >15% |
| **Construction defects period** | 12-24 months | 6-12 months | <6 months |
| **Payment terms (B2B)** | 30 days | 45-60 days | >60 days |
| **Termination notice (B2B)** | 30-90 days | 14-30 days | <14 days |

---

## State-Specific Quick Reference

### New South Wales
- **Property:** Conveyancing Act 1919, Real Property Act 1900, Strata Schemes Management Act 2015
- **Employment:** Long service leave — 2 months after 10 years
- **Building:** Design and Building Practitioners Act 2020 (duty of care)
- **Courts:** Supreme Court, District Court, Local Court

### Victoria
- **Property:** Property Law Act 1958, Transfer of Land Act 1958, Owners Corporations Act 2006
- **Consumer:** Australian Consumer Law and Fair Trading Act 2012 (good faith implied)
- **Employment:** Long service leave — 13 weeks after 15 years (pro rata after 7)
- **Courts:** Supreme Court, County Court, Magistrates' Court

### Queensland
- **Property:** Property Law Act 1974, Land Title Act 1994, Body Corporate and Community Management Act 1997
- **Employment:** Long service leave — 8.67 weeks after 10 years
- **Building:** Queensland Building and Construction Commission Act 1991
- **Courts:** Supreme Court, District Court, Magistrates Court

### Western Australia
- **Property:** Property Law Act 1969, Transfer of Land Act 1893, Strata Titles Act 1985
- **Employment:** Long service leave — 8.67 weeks after 10 years
- **Courts:** Supreme Court, District Court, Magistrates Court

### South Australia
- **Property:** Law of Property Act 1936, Real Property Act 1886, Community Titles Act 1996
- **Employment:** Long service leave — 13 weeks after 10 years
- **Courts:** Supreme Court, District Court, Magistrates Court

### Tasmania
- **Property:** Conveyancing and Law of Property Act 1884, Land Titles Act 1980, Strata Titles Act 1998
- **Employment:** Long service leave — after 10 years
- **Courts:** Supreme Court, Magistrates Court

### Australian Capital Territory
- **Property:** Civil Law (Property) Act 2006, Land Titles Act 1925, Unit Titles Act 2001
- **Employment:** Long service leave — 8.67 weeks after 7 years
- **Courts:** Supreme Court, Magistrates Court

### Northern Territory
- **Property:** Law of Property Act 2000, Land Title Act 2000, Unit Title Act 2009
- **Employment:** Long service leave — after 10 years
- **Courts:** Supreme Court, Local Court

---

## Negotiability Guide

| Rating | Meaning | Examples |
|--------|---------|----------|
| **High** | Usually accepted | Mutual termination, data export, cure periods |
| **Medium** | Depends on leverage | Liability cap increases, price caps |
| **Low** | Rarely changed | Statutory requirements, regulatory terms |
| **None** | Non-negotiable | ACL consumer guarantees, award entitlements, NES |

**Power dynamic factors:**
- Large corporation + small supplier = more leverage for corporation
- Standard form contract + consumer = ACL protections apply
- Competitive market = more leverage
- Sole-source supplier = less leverage
- Regulated terms = no leverage (legally required)

---

## Bundled Resources

This skill includes reference documents in the `references/` folder:
- `consumer-law-checklist.md` — Detailed ACL compliance checklist
- `contract-redflags.md` — Quick reference red flag table for all document types
- `state-property-table.md` — Property law by state/territory

Read the relevant reference file when the user's task matches its topic.

---

## Guardrails

- **Not legal advice:** Always recommend review by a solicitor admitted in the relevant Australian jurisdiction
- **Jurisdiction matters:** State/territory law can vary significantly; always identify the applicable jurisdiction
- **Statutory non-excludable rights:** Never suggest that consumer guarantees, NES, or award entitlements can be excluded
- **Express uncertainty:** Say when interpretation is unclear or when case law is unsettled
- **No hallucination:** Only reference text actually in the document; cite actual statutes and cases
- **Show what's acceptable:** Always include "Reviewed & Acceptable" section
- **Document status matters:** Note if already executed (review is informational)
- **Cultural competence:** Australian legal culture differs from US/UK — no billable hour culture in some areas, different court structures, tribunal systems
