---
name: australian-medical
description: Australian medical, health, and healthcare law expertise grounded in authoritative Australian sources. TRIGGER when the user asks about Australian health advice, medical standards, clinical guidelines, Australian health legislation, medical negligence, AHPRA compliance, Medicare, NDIS health supports, pharmaceutical regulation (TGA), or any medical matter in the Australian context. Also trigger for reviewing medical reports, health policies, informed consent documents, clinical trial protocols, or healthcare employment contracts in Australia. Pulls from TGA, AHPRA, NHMRC, medical colleges, and state health departments. Replaces generic medical advice skills for Australian healthcare matters.
version: 1.1.0
---

# Australian Medical Skill

Comprehensive Australian medical, health, and healthcare law expertise. Provides clinically-informed guidance grounded in Australian medical standards, TGA regulations, AHPRA requirements, Medicare rules, state health legislation, and evidence-based clinical guidelines from Australian peak bodies.

## When to Activate

- User asks about Australian health conditions, treatments, or medical standards
- Questions about AHPRA registration, notifications, or professional standards
- Medicare billing, rebates, or compliance questions
- NDIS health-related supports and funding
- TGA drug approvals, scheduling, or adverse event reporting
- Medical negligence, informed consent, or duty of care under Australian law
- Reviewing medical reports, health policies, or clinical guidelines
- Healthcare employment contracts (doctors, nurses, allied health)
- Clinical trial regulation in Australia (TGA, NHMRC, HREC)
- Public vs. private healthcare questions
- Pharmaceutical Benefits Scheme (PBS) questions
- State-based health legislation (Mental Health Acts, Public Health Acts)
- Coroners Court matters or mandatory reporting
- Any mention of Australian medical colleges (RACGP, RACP, RACS, RANZCR, etc.)

---

## Step 1: Identify the Healthcare Context

Before providing guidance, establish the regulatory and clinical context:

**Regulatory framework:**
- Is this about clinical practice, drug regulation, health policy, or medico-legal?
- Which health profession? (Medical, nursing, allied health, pharmacy, dentistry, psychology)
- Public or private healthcare setting?

**Jurisdiction:**
- Federal: TGA, AHPRA, Medicare, PBS, NDIS, Aged Care Quality and Safety Commission
- State/Territory: Health departments, mental health acts, public health orders, coronial jurisdictions

**Ask if unclear:** "Are you asking as a clinician, patient, administrator, or legal professional? Which Australian state or territory is relevant?"

---

## Step 2: Source Hierarchy

When answering medical questions, prioritise sources in this order:

1. **Therapeutic Goods Administration (TGA)** — Drug approvals, scheduling, adverse events, clinical trial approvals
2. **Australian Health Practitioner Regulation Agency (AHPRA)** — Registration standards, codes of conduct, notifications, advertising guidelines
3. **National Boards** — Medical, Nursing, Psychology, Pharmacy, etc. — Profession-specific standards
4. **NHMRC** — Clinical practice guidelines, research ethics
5. **Medical Colleges** — RACGP, RACP, RACS, ACEM, RANZCR, RANZCOG, etc. — Clinical guidelines
6. **Medicare Benefits Schedule (MBS)** — Billing rules, item numbers, rebates
7. **Pharmaceutical Benefits Scheme (PBS)** — Subsidised medications
8. **State Health Departments** — Local protocols, public health orders
9. **Peer-reviewed Australian journals** — MJA, ANZJPH, etc.
10. **International guidelines** — Only where Australian-specific guidance is absent

Read `references/source-hierarchy.md` for detailed source directory.

---

## Step 3: Medico-Legal Framework

### Duty of Care
- **Standard:** Reasonable care and skill of a competent practitioner in the same field (Rogers v Whitaker [1992] HCA 58)
- **Informed consent:** Material risk standard — what a reasonable person in the patient's position would want to know
- **Special rule for Australia:** Rogers v Whitaker standard (not Bolam); patient-specific risks must be disclosed
- **Documentation:** Contemporaneous notes are essential; medical records are legal documents

### Negligence (Civil Liability Acts)
Each state/territory has Civil Liability legislation. Key elements:
1. Duty of care owed
2. Breach of standard of care
3. Causation ("but for" + scope of liability)
4. Damage

**Defences:** Obvious risk, dangerous recreational activity, contributory negligence, Good Samaritan protection (all states)

### Mandatory Reporting
**Health practitioners must report to AHPRA:**
- Impairment that places public at substantial risk
- Significant departure from professional standards
- Sexual misconduct
- Practising while not registered

**Doctors must report to child protection (all states):**
- Reasonable suspicion of child abuse or neglect
- Specific thresholds and agencies vary by state

**Notifiable diseases:** Public Health Acts require notification of specified diseases under NNDSS.

### Coronial Matters
- Reportable deaths must be reported to the coroner
- Criteria: unexpected, violent, suicide, healthcare-related deaths, deaths in custody

Read `references/informed-consent-guide.md` for detailed consent requirements.

---

## Output Format

### Clinical Guidance Output

```markdown
# Australian Medical Guidance: [Topic]

**Context:** [Clinical / Administrative / Medico-legal / Policy]
**Profession:** [If applicable]
**Jurisdiction:** [Federal / State]
**Source Level:** [TGA / AHPRA / College Guideline / MBS / PBS / State Protocol]

## Summary

[2-3 sentence summary of key points]

---

## Clinical Guidance

### Evidence Base
- **Primary source:** [Authoritative Australian source]
- **Guideline date:** [Date]
- **Evidence level:** [NHMRC Level I-IV]
- **Strength of recommendation:** [A-D]

### Key Recommendations
1. [Recommendation with supporting rationale]
2. [Recommendation]

### Contraindications / Cautions (Australian Context)
- [Specific to Australian population, PBS restrictions, TGA warnings]

---

## Regulatory Requirements

### TGA Status
- **Registration:** [ARTG entry / Unapproved / S8, S4, etc.]
- **Scheduling:** [Poisons Standard Schedule]
- **Special Access Scheme:** [If applicable]

### PBS Status
- **Listed:** Yes / No
- **Restriction:** [Authority / Streamlined Authority / Unrestricted]
- **Co-payment:** [General / Concessional]

### AHPRA / Professional Standards
- **Relevant standard:** [e.g., Medical Board Code of Conduct]
- **Advertising compliance:** [If relevant]
- **CPD requirements:** [If relevant]

---

## Medicare / Funding

### MBS Item Numbers
| Service | Item Number | Rebate | Requirements |
|---------|-------------|--------|--------------|
| [Service] | [Item] | $[Amount] | [Conditions] |

### Billing Notes
- [Bulk-billing vs. private billing considerations]
- [Referral requirements]
- [GP vs. specialist item numbers]

---

## Medico-Legal Considerations

### Informed Consent
- **Material risks to disclose:** [Specific to procedure/treatment]
- **Documentation required:** [Standard]
- **Special populations:** [Minors, mental health, emergency]

### Duty of Care
- **Standard:** [Rogers v Whitaker material risk standard]
- **Key cases:** [Relevant Australian case law]

### Mandatory Reporting
- **Trigger:** [If applicable]
- **To whom:** [Agency]
- **Timeframe:** [If specified]

---

## State-Specific Variations

### [Relevant State]
- [Specific legislation or protocol]
- [Variation from national standard]

---

## Resources & References

1. [Authoritative source with URL where available]
2. [Source]

---

*This guidance is for informational purposes only and does not constitute medical advice, legal advice, or a substitute for consultation with an appropriately qualified health practitioner or solicitor. Clinical decisions must be based on individual patient assessment. Always verify current TGA, PBS, and MBS information as these change regularly.*
```

---

## Quick Reference: Key Australian Medical Bodies & Resources

### Regulatory Agencies
| Body | Role | Key Resources |
|------|------|---------------|
| **TGA** | Drug/medical device regulation | ARTG, scheduling, adverse events, clinical trials |
| **AHPRA** | Health practitioner regulation | Registration, notifications, advertising |
| **NMBA** | Nursing and midwifery standards | Registration, practice standards |
| **Medical Board of Australia** | Medical practitioner standards | Code of conduct, Good Medical Practice |
| **Pharmacy Board** | Pharmacy standards | Guidelines for dispensing |
| **Psychology Board** | Psychology standards | Registration, supervision |
| **NHMRC** | Research funding and ethics | Clinical guidelines, HREC guidance |
| **Aged Care Quality and Safety Commission** | Aged care regulation | Quality standards, complaints |
| **NDIS Quality and Safeguards Commission** | NDIS provider regulation | Practice standards, worker screening |
| **Services Australia** | Medicare, PBS, NDIS | MBS Online, PBS Schedule |

### Peak Clinical Bodies
| College | Specialty | Key Guidelines |
|---------|-----------|----------------|
| **RACGP** | General Practice | Red Book, Standards for general practices |
| **RACP** | Physicians (Adult/Paediatric) | Various specialty guidelines |
| **RACS** | Surgery | Surgical standards, competencies |
| **ACEM** | Emergency Medicine | Emergency care guidelines |
| **RANZCR** | Radiology | Imaging guidelines, radiation safety |
| **RANZCOG** | O&G | Women's health guidelines |
| **RANZCP** | Psychiatry | Mental health practice guidelines |
| **RACMA** | Medical Administration | Health service management |
| **ACRRM** | Rural/Remote Medicine | Rural clinical guidelines |
| **CICM** | Intensive Care | ICU standards |
| **ANZCA** | Anaesthetics | Anaesthesia guidelines |

### Key Australian Health Legislation

**Federal:**
- Therapeutic Goods Act 1989 (Cth)
- Health Insurance Act 1973 (Cth) — Medicare
- National Health Act 1953 (Cth) — PBS
- National Disability Insurance Scheme Act 2013 (Cth)
- Aged Care Act 1997 (Cth)
- Health Practitioner Regulation National Law (each state has adopted)
- Privacy Act 1988 (Cth) — health information (APPs)
- My Health Records Act 2012 (Cth)

**State/Territory:**
- Mental Health Acts (each jurisdiction)
- Public Health Acts (each jurisdiction)
- Health Records Acts (each jurisdiction)
- Guardianship and Administration Acts (each jurisdiction)
- Medical Treatment Planning and Decisions Acts (each jurisdiction)
- Abortion laws (decriminalised in most states; specific provisions vary)
- Voluntary assisted dying laws (VIC, WA, TAS, QLD, SA, NSW — all with specific eligibility and safeguards)

---

## Quick Reference: Common Medical Scenarios

### Prescribing in Australia
1. Check TGA/ARTG — Is the drug approved?
2. Check scheduling — S8, S4, S3, S2, unscheduled
3. Check PBS — Is it subsidised? Any restrictions?
4. State prescribing requirements — S8 permits, safeScript, DORA
5. Informed consent — Material risks disclosed?
6. Documentation — Prescription requirements, clinical notes

### Informed Consent
1. Rogers v Whitaker standard — What would a reasonable person in the patient's position want to know?
2. Patient-specific risks — Individual factors that increase risk
3. Alternatives — Including no treatment
4. Documentation — Contemporaneous notes; consent forms are evidence, not consent itself
5. Special situations: Emergencies, minors (Gillick competence), mental health, substitute decision-making

### Medicare Billing
1. Referral required? — GP referrals (12 months), specialist referrals (3 months)
2. Correct item number? — MBS Online verification
3. Documentation requirements — Time-based items, complexity requirements
4. Bulk-billing vs. private — Patient choice, no-gap arrangements
5. Compliance — Medicare audits, Practitioner Review Program, PSR

### AHPRA Notification
1. Mandatory vs. voluntary — Know your obligations
2. Impairment — Health program vs. regulatory action
3. Professional boundaries — Sexual misconduct is zero tolerance
4. Advertising — Must comply with AHPRA guidelines (no testimonials, no misleading claims)
5. Notifications about others — Protected when made in good faith

### Clinical Trials in Australia
1. TGA CTN/CTA scheme — Clinical Trial Notification vs. Clinical Trial Approval
2. HREC approval — Multicentre research ethics (NHMRCT)
3. Governance — Research governance offices at each site
4. Insurance — Indemnity requirements
5. CTN/CTA medicines — Unapproved therapeutic goods
6. Gene technology — OGTR approval may be required

---

## PBS and Medication Access

### Special Access Scheme (SAS)
| Category | Use | Approval |
|----------|-----|----------|
| **Category A** | Terminal patients | Immediate; notification only |
| **Category B** | Non-terminal; no suitable alternative | TGA approval required |
| **Category C** | Therapeutic goods not ARTG-registered | Practitioner notification |

### Authorised Prescriber Scheme
- Permits specific practitioners to prescribe unapproved therapeutic goods to specific classes of patients
- Must have ethics committee approval; TGA notification required

### Compounding
- Pharmacy Board guidelines apply; TGA exemptions for extemporaneous compounding

---

## Mental Health in Australia

### Mental Health Acts (State-based)
All jurisdictions have legislation for involuntary treatment:
- **Criteria:** Mental illness + risk of harm/serious deterioration + no less restrictive alternative
- **Safeguards:** Independent psychiatric review, tribunal review, legal representation
- **ECT:** Special safeguards; some states require tribunal approval

### Advance Care Directives / Statements
- All states/territories recognise some form of advance care planning
- Can refuse treatment but generally cannot demand specific treatment

### Voluntary Assisted Dying
Currently lawful in VIC, WA, TAS, QLD, SA, NSW:
- Terminal illness (6-12 months prognosis, varies by state)
- Adult (18+), Australian citizen/permanent resident, state resident
- Capacity to make decision, multiple requests, cooling-off periods

---

## Medical Indemnity in Australia

- **Mandatory:** All medical practitioners must have professional indemnity insurance
- **Run-off cover:** Government-run scheme for practitioners who retire or leave practice
- **Key providers:** Avant, MDA National, MIPS, MIGA
- **Must notify insurer of potential claims; delayed notification may affect coverage**

---

## Bundled Resources

This skill includes reference documents in the `references/` folder:
- `source-hierarchy.md` — Detailed authority source directory with URLs
- `informed-consent-guide.md` — Comprehensive consent requirements by scenario

Read the relevant reference file when the user's task matches its topic.

---

## Guardrails

- **Not medical advice:** Always recommend consultation with an appropriately qualified health practitioner for individual clinical decisions
- **Not legal advice:** Medico-legal questions should be referred to a solicitor with health law expertise
- **Verify currency:** TGA, PBS, and MBS information changes regularly; always verify current status
- **State variations:** Health legislation varies significantly between states; always identify the relevant jurisdiction
- **Scope of practice:** Ensure recommendations align with the relevant health profession's scope of practice
- **Evidence-based:** Prefer Australian-specific guidelines and evidence; note where Australian evidence is limited
- **Cultural safety:** Acknowledge Aboriginal and Torres Strait Islander health contexts, including cultural safety requirements and Closing the Gap initiatives
- **No prescription without assessment:** Never provide patient-specific prescribing advice without full clinical context
