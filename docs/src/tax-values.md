# Tax values that the app uses

This page is built from the data files of the app ({{ note }}). Do not edit `docs/tax-values.md`:
edit `docs/src/tax-values.md` and run `python scripts/build_docs.py`.

## Forms 1099

| Form and box | Tax year 2025 | Tax year 2026 |
|---|---|---|
| 1099-NEC box 1 (nonemployee compensation) | {{ money(value("1099_threshold:1099-NEC:1a", 2025)) }} | {{ money(value("1099_threshold:1099-NEC:1a", 2026)) }} |
| 1099-MISC box 1 (rents) | {{ money(value("1099_threshold:1099-MISC:1", 2025)) }} | {{ money(value("1099_threshold:1099-MISC:1", 2026)) }} |
| 1099-MISC box 2 (royalties) | {{ money(value("1099_threshold:1099-MISC:2", 2025)) }} | {{ money(value("1099_threshold:1099-MISC:2", 2026)) }} |
| 1099-INT box 1 (interest) | {{ money(value("1099_threshold:1099-INT:1", 2025)) }} | {{ money(value("1099_threshold:1099-INT:1", 2026)) }} |

The backup withholding rate of tax year 2026 is {{ value("backup_withholding_rate", 2026) }}%.

## Cash of more than a threshold (Form 8300)

Cash from one payer of more than {{ money(value("form_8300_threshold", 2026)) }} (2026) within 12 months makes a Form 8300 case. The form is due {{ data("form_8300")["rows"][0]["due_days"] }} days after the cash, and the payer statement by January {{ data("form_8300")["rows"][0]["statement_due"]["day"] }} of the next year.

## Depreciation (tax year 2026)

| Value | Amount |
|---|---|
| Section 179 dollar limitation | {{ money(value("section_179_limit", 2026)) }} |
| Section 179 phase-out threshold | {{ money(value("section_179_phase_out", 2026)) }} |
| 280F limit of a passenger vehicle, year 1, with bonus | {{ money(value("280f_limit:bonus:1", 2026)) }} |
| 280F limit of a passenger vehicle, year 1, no bonus | {{ money(value("280f_limit:no_bonus:1", 2026)) }} |

## Banking and the cash method

| Value | Amount |
|---|---|
| Same Day ACH limit for each payment (2026) | {{ money(value("same_day_ach_limit", 2026)) }} |
| Gross receipts test of section 448(c), tax year 2026 | {{ money(value("gross_receipts_test_448c", 2026)) }} |

## Unclaimed property (vendor checks)

| State | Dormancy (years) | Report due |
|---|---|---|
{% for row in data("unclaimed_property_rules")["rows"] if row["dormancy_years"].get("vendor") %}| {{ row["state"] }} | {{ "%g" % row["dormancy_years"]["vendor"] }} | {{ month(row["report_due"]["month"]) }} {{ row["report_due"]["day"] }} |
{% endfor %}
