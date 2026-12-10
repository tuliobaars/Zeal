# Statistical Analysis Plan

**Protocol Title:** A Phase 3, Randomized, Double-Blind, Placebo-Controlled Study of Zealumab Plus Platinum-Doublet Chemotherapy in Adults With Previously Untreated Advanced Non-Small Cell Lung Cancer (ZEAL-LUNG 1)

| Field | Value |
|---|---|
| Protocol Number | ACME-ONC-402 |
| Protocol Version | 1.0 |
| SAP Version | 1.0 |
| SAP Date | 2026-04-10 |
| Sponsor | Acme Therapeutics |

> SYNTHETIC DOCUMENT. All names, products, sponsors and data are fictitious and for software testing only.

## 4. Analysis Sets

| Analysis Set | Flag | Definition |
|---|---|---|
| Intent-to-Treat Population | ITTFL | All randomized participants, analyzed according to randomized treatment |
| Safety Population | SAFFL | All randomized participants who received at least one dose of study treatment |

## 5. Analysis Datasets

- ADSL: subject-level analysis dataset
- ADAE: adverse events
- ADTTE: time-to-event endpoints (OS, PFS)
- ADRS: tumor response per RECIST 1.1
- ADLB: laboratory results

## 6. Planned Tables, Figures and Listings

### 6.1 Tables

| Output ID | Title | Template | Population | Datasets | Milestone | Method | Footnotes |
|---|---|---|---|---|---|---|---|
| T-14.1.1 | Participant Disposition | DST01 | ITT | ADSL | IA1 | Counts and percentages by arm | Percentages based on randomized participants. |
| T-14.1.2 | Demographic and Baseline Characteristics | DMT01 | ITT | ADSL | IA1 | Descriptive statistics by arm | |
| T-14.2.1 | Overall Survival | TTET01 | ITT | ADTTE, ADSL | DBL | Stratified log-rank test; stratified Cox model for HR | Stratified by PD-L1 status and histology.; Median OS by Kaplan-Meier. |
| T-14.2.2 | Objective Response Rate | RSPT01 | ITT | ADRS, ADSL | DBL | Cochran-Mantel-Haenszel test | Responses confirmed per RECIST 1.1. |
| T-14.3.1 | Treatment-Emergent Adverse Events by SOC and PT | AET02 | Safety | ADAE, ADSL | DBL | Counts and percentages by arm | MedDRA version 27.0.; A participant is counted once per SOC and PT. |

### 6.2 Figures

| Output ID | Title | Template | Population | Datasets | Milestone |
|---|---|---|---|---|---|
| F-14.2.1 | Kaplan-Meier Plot of Overall Survival | KMG01 | ITT | ADTTE | DBL |
| F-14.2.2 | Forest Plot of ORR by Subgroup | FSTG01 | ITT | ADRS | CSR |

### 6.3 Listings

| Output ID | Title | Template | Population | Datasets | Milestone |
|---|---|---|---|---|---|
| L-16.2.7 | Listing of Adverse Events | AEL01 | Safety | ADAE | CSR |
