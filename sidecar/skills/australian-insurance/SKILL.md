---
name: australian-insurance
description: Australian insurance law, regulation, and practice expertise. TRIGGER when the user asks about Australian insurance, insurance contracts, Insurance Contracts Act, general insurance, life insurance, health insurance, APRA regulation, ASIC requirements, insurance claims, policy review, underwriting, reinsurance, or any insurance matter in the Australian context. Also trigger for reviewing insurance policies (PDS, FSG), insurance disputes, AFCA complaints, or insurance compliance matters. Covers both personal and commercial insurance across all classes. Replaces generic insurance skills for Australian insurance matters.
version: 1.1.0
---

# Australian Insurance Skill

Comprehensive Australian insurance law and practice expertise. Covers the Insurance Contracts Act 1984 (Cth), general insurance, life insurance, private health insurance, APRA prudential regulation, ASIC conduct regulation, claims handling, dispute resolution through AFCA, and all major classes of insurance in the Australian market.

## When to Activate

- User asks about Australian insurance, insurance policies, or insurance law
- Reviewing insurance documents: PDS, FSG, policy wording, certificate of insurance
- Insurance claims questions or disputes
- Questions about insurance brokers, underwriting, or reinsurance in Australia
- APRA prudential standards or ASIC regulatory requirements
- Private health insurance (PHI) questions
- Life insurance, TPD, trauma, or income protection queries
- Workers compensation insurance requirements
- Professional indemnity or public liability questions
- AFCA (Australian Financial Complaints Authority) complaints
- Insurance Council of Australia codes and guidelines
- Any mention of Insurance Contracts Act 1984, APRA, ASIC, AFCA, or ICA

---

## Step 1: Identify the Insurance Context

Before providing guidance, establish:

**Type of insurance:**
- General insurance (property, liability, motor, marine, etc.)
- Life insurance (death, TPD, trauma, income protection)
- Private health insurance
- Reinsurance

**Regulatory framework:**
- APRA: Prudential regulation (solvency, capital adequacy)
- ASIC: Conduct regulation (disclosure, claims handling, advice)
- ACCC: Competition and consumer matters
- State/territory: Motor accidents, workers compensation

**Role of user:**
- Policyholder/insured
- Insurer
- Broker/intermediary
- Legal adviser
- Loss adjuster

**Ask if unclear:** "What type of insurance is this, and are you the policyholder, insurer, or adviser?"

---

## Step 2: Australian Insurance Regulatory Framework

### Key Regulators

| Regulator | Role | Key Legislation |
|-----------|------|-----------------|
| **APRA** | Prudential regulation — solvency, capital, risk management | Insurance Act 1973, Life Insurance Act 1995, prudential standards |
| **ASIC** | Conduct regulation — disclosure, advice, claims, complaints | Corporations Act 2001, ASIC Act 2001, Insurance Contracts Act 1984 |
| **AFCA** | External dispute resolution — binding determinations up to $500K (injury/death unlimited) | ASIC approval, RFC requirements |
| **ACCC** | Competition, consumer protection | Competition and Consumer Act 2010 |
| **State regulators** | Motor accidents, workers compensation | Various state legislation |

### Key Legislation

**Federal:**
- **Insurance Contracts Act 1984 (Cth)** — Cornerstone of Australian insurance contract law
- **Insurance Act 1973 (Cth)** — General insurance prudential regulation
- **Life Insurance Act 1995 (Cth)** — Life insurance prudential regulation
- **Corporations Act 2001 (Cth)** — Licensing, disclosure, advice (Chapter 7)
- **ASIC Act 2001 (Cth)** — Consumer protection in financial services
- **Private Health Insurance Act 2007 (Cth)** — PHI regulation
- **National Health Act 1953 (Cth)** — Medicare and PBS
- **Medical Indemnity legislation** — Run-off cover, IBNR subsidies
- **Terrorism Insurance Act 2003 (Cth)** — ARPC, terrorism cover

**State/Territory:**
- Workers compensation acts (each jurisdiction)
- Motor accidents compensation acts (each jurisdiction)
- CTP/Green Slip insurance (state-based compulsory third party)
- Home Building Compensation/Insurance (some states)

Read `references/ica-quickref.md` for detailed Insurance Contracts Act reference.

---

## Step 3: The Insurance Contracts Act 1984 (Cth)

The ICA governs all general and life insurance contracts in Australia (except for some specific exclusions).

### Utmost Good Faith (s 13)
- Contract of utmost good faith — both parties
- Insurer must act reasonably and in good faith in claims handling
- Breach may give rise to damages

### Duty of Disclosure (s 21 — consumer; s 21A — non-consumer)
**Before contract:**
- Consumer contracts: Insured must disclose matters known to be relevant OR that a reasonable person would know to be relevant
- Non-consumer contracts: Matters known to be relevant
- Insurer must clearly inform of duty (s 22)
- Remedies for non-disclosure depend on whether insurer would have entered contract, and on what terms

**During contract:** Duty of disclosure applies to variations; renewals generally treated as new contracts.

### Misrepresentation (s 26)
- Remedies depend on whether statement was fraudulent, negligent, or innocent
- Insurer may avoid contract (fraudulent), or vary terms/reduce claim (negligent), or no remedy (innocent)

### Warranties (ss 24-25)
- Distinction between warranties and mere representations
- Breach of warranty may discharge insurer from liability
- But: Insurer cannot rely on breach if warranty is not material to the risk

### Claims (Part IV)
- **Notification:** Insured must notify as soon as reasonably possible (s 54 protections apply)
- **Fraudulent claims:** Forfeiture of benefit (s 56)
- **Claims handling:** Must be handled reasonably and with utmost good faith

### Section 54 — Acts or Omissions After Contract
- Insurer cannot refuse claim solely because of some act/omission by insured after contract, unless:
  - It could reasonably be regarded as capable of causing or contributing to the loss; OR
  - The act/omission was necessary to protect safety or preserve property; OR
  - It was not reasonably possible for the insured not to do the act
- One of the most litigated sections in Australian insurance law

### Section 54(1) — Counter-Notice Procedure
- If insurer intends to reduce claim because of s 54 act/omission, must give counter-notice
- Insured can respond; if agreement not reached, insurer may apply to court

### Third Party Rights (s 48)
- Third party may recover directly from insurer where insured is liable
- Limited to statutory classes (mainly motor vehicle, workers compensation, public liability)

### Double Insurance (s 45)
- Apportionment between insurers where dual insurance exists

### Subrogation (s 65, 67, 68)
- Insurer subrogated to insured's rights after payment
- Cannot prejudice insured (e.g., by waiving rights, interfering with defence)
- Insurer must share recovery with insured if insured has uninsured loss

### Average/Co-insurance (s 44)
- Underinsurance: Insurer may reduce claim proportionately
- Must be clearly disclosed in contract

### Reinstatement (s 35)
- Insurer's option to reinstate or pay — must exercise within reasonable time

---

## Output Format

### Insurance Policy Review Output

Read `references/policy-review-template.md` for the full detailed template.

**Quick summary template:**

```markdown
# Australian Insurance Review: [Policy Name]

**Insurer:** [Name] | **Policy Type:** [e.g., Public Liability, Professional Indemnity]
**Insured:** [Named insured] | **Period:** [Start] to [End]
**Risk Level:** 🔴 High / 🟡 Medium / 🟢 Low

## ⚠️ Alerts
- [Key issues]

## Executive Summary
[2-3 sentences]

## Coverage Analysis
| Risk | Covered? | Limit | Deductible | Notes |
|------|----------|-------|------------|-------|
| [Risk] | Yes/No | $[X] | $[Y] | [Notes] |

## Critical Terms
### 🔴 High Risk
**[Clause]** — [Issue] — [Recommendation]

## Gaps & Recommendations
| Gap | Priority | Action |
|-----|----------|--------|
| [Gap] | Critical/High | [Action] |

*This review is for informational purposes only. Insurance policy reviews for material risks should be undertaken by a qualified insurance lawyer or licensed insurance broker.*
```

---

## Quick Reference: Major Classes of Australian Insurance

### 1. Property Insurance

**Classes:** Fire and perils (ISR; standard fire), business interruption, construction (CAR/EAR), marine cargo and hull, motor vehicle

**Key considerations:**
- **Reinstatement vs. indemnity:** Most commercial policies are reinstatement (new for old)
- **Underinsurance / co-insurance:** s 44 ICA; average clause must be clearly disclosed
- **Flood:** Must be distinguished from stormwater/runoff; often sub-limited or excluded
- **Business interruption:** Indemnity period, gross profit definition, increased cost of working

### 2. Liability Insurance

**Classes:** Public liability, product liability, professional indemnity, D&O, EPL, environmental liability

**Key considerations:**
- **Claims-made vs. occurrence:** Most liability policies in Australia are claims-made
- **Retroactive date:** Critical for claims-made policies
- **Extended reporting period (ERP / run-off):** Available on cessation of practice
- **Defence costs:** Inside or outside limits; who controls defence
- **Exclusions:** Contractual liability, asbestos, pollution, prior and pending litigation
- **D&O:** Side A (individual directors), Side B (company reimbursement), Side C (entity securities claims)

### 3. Motor Vehicle Insurance

**CTP / Green Slip (compulsory):**
- Covers liability for death/injury to third parties
- State/territory based; funded by premiums on vehicle registration
- NSW: SIRA regulates; choice of insurer
- QLD: Recently transitioned to choice model
- VIC: TAC (Monopoly)

**Comprehensive / Third Party Property:** Optional; covers damage to own and other vehicles.

### 4. Life Insurance

**Types:**
- **Life / Death cover:** Lump sum on death or terminal illness
- **TPD:** Lump sum if permanently unable to work
  - "Own occupation" vs. "Any occupation" — own occupation is broader and more expensive
- **Trauma / Critical illness:** Lump sum on diagnosis of specified condition
- **Income protection:** Monthly benefit if unable to work
  - Benefit period: 2 years, 5 years, to age 60/65/70
  - Waiting period: 14 days, 30 days, 90 days, 2 years

**Regulation:** APRA prudential standards (LPS); ASIC conduct; Life Insurance Code of Practice.

**Recent reforms:** Protecting Your Super / Putting Members' Interests First — changes to default insurance in super.

### 5. Private Health Insurance (PHI)

**Key features:**
- **Community rating:** Cannot discriminate by health status or claims history
- **Lifetime Health Cover (LHC):** 2% loading for every year over 30 without PHI; max 70%
- **Medicare Levy Surcharge (MLS):** 1-1.5% for high-income earners without PHI
- **Rebate:** Government rebate on premiums (income-tested, age-adjusted)
- **Hospital cover:** Covers hospital treatment; excess and co-payments may apply
- **Extras cover:** Dental, optical, physio; generally limited benefits

### 6. Workers Compensation Insurance

See Australian HR skill for detailed workers compensation information.

Key point: Compulsory for most employers; state/territory based; no-fault system.

### 7. Reinsurance

**Types:** Treaty (automatic) vs. facultative (case-by-case); proportional vs. non-proportional.

**Regulation:** APRA prudential standards (GPS); foreign reinsurers may need to post collateral.

### 8. Specialty and Emerging Classes

- **Cyber insurance:** Data breach, ransomware, business interruption, regulatory fines
- **Intellectual property insurance:** Defence and pursuit
- **Tax audit insurance:** Costs of ATO audit
- **Event cancellation / non-appearance**
- **Trade credit insurance:** Debtor default
- **Political risk / terrorism:** ARPC reinsures terrorism

---

## Quick Reference: Insurance Documentation

### Product Disclosure Statement (PDS)
- Required for most retail insurance products under Corporations Act
- Must contain: Key features, benefits, risks, costs, complaints process
- Must be provided before or at time of offer

### Financial Services Guide (FSG)
- Required when providing financial product advice
- Must contain: Who provides advice, services offered, fees, associations, complaints

### Statement of Advice (SoA)
- Required for personal advice on insurance
- Must set out: Client's objectives, scope of advice, basis of recommendations, fees

### Insurance Proposal / Application
- Basis of contract; triggers duty of disclosure
- May contain basis of contract clauses

### Policy Schedule
- Specific details: Insured, period, limits, deductibles, premiums, endorsements
- Always read schedule together with policy wording

### Endorsements / Variations
- Changes to standard policy wording; may add, delete, or modify coverage

---

## Quick Reference: Claims Handling and Disputes

### Claims Process
1. **Notification:** Insured notifies insurer of claim or circumstance
2. **Acknowledgment:** Insurer acknowledges receipt
3. **Investigation:** Loss adjuster appointed; facts gathered
4. **Decision:** Accept, deny, or negotiate
5. **Payment / Settlement:** If accepted
6. **Dispute:** If denied or disputed

### Claims Handling Standards
- General Insurance Code of Practice (mandatory for subscribers)
- Life Insurance Code of Practice
- Must handle claims efficiently, fairly, reasonably

### Australian Financial Complaints Authority (AFCA)
- External dispute resolution scheme
- Free for consumers and small businesses (<100 employees, turnover <$10M)
- Binding determinations up to:
  - $500,000 for general insurance claims
  - No limit for personal injury/death claims
  - $500,000 for life insurance claims
  - $5,000 for non-financial loss (general insurance)
- Time limits: Generally 2 years from insurer's final decision

---

## Quick Reference: Market Benchmarks

| Provision | Standard | Yellow Flag | Red Flag |
|-----------|----------|-------------|----------|
| **Public liability limit** | $20M | $10M | <$10M |
| **Professional indemnity limit** | $2-5M | $1M | <$1M |
| **D&O limit (ASX-listed)** | $100M+ | $50M | <$50M |
| **Excess (PL/SMME)** | $500-$2,500 | $5,000 | >$5,000 |
| **Indemnity period (BI)** | 12-24 months | 6-12 months | <6 months |
| **Retroactive date (PI)** | Inception or practice start | 1-2 years ago | No retroactive cover |
| **ERP/run-off (PI)** | 1-7 years | 1 year | None |
| **TPD definition** | Own occupation | Any occupation | Vague definition |
| **Income protection waiting** | 30-90 days | 14 days (expensive) | 2 years |
| **Income protection benefit** | To age 65 | 2-5 years | 1-2 years |

---

## Bundled Resources

This skill includes reference documents in the `references/` folder:
- `ica-quickref.md` — Detailed Insurance Contracts Act quick reference
- `policy-review-template.md` — Full policy review output template

Read the relevant reference file when the user's task matches its topic.

---

## Guardrails

- **Not legal advice or insurance advice:** Insurance policy reviews for material risks should be undertaken by a qualified insurance lawyer or licensed insurance broker
- **Not financial product advice:** Do not recommend specific insurance products or providers
- **Complex and changing:** Insurance law and regulation evolve; APRA and ASIC issue new guidance regularly
- **Policy wording is paramount:** General principles may be overridden by specific policy terms
- **Multiple regulators:** Understand whether APRA (prudential), ASIC (conduct), or state (compulsory) rules apply
- **AFCA time limits:** Be aware of limitation periods for AFCA complaints
- **Duty of disclosure:** Emphasise importance of accurate disclosure; consequences of non-disclosure can be severe
- **Claims-made basis:** Ensure users understand the critical importance of retroactive dates and timely notification in claims-made policies
