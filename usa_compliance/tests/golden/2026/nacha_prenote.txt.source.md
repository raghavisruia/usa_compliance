# Golden file: NACHA prenote file (ACH-05)

Source: SRC-BNK-01, Nacha ACH Guide for Developers, factual excerpt `ach-file-layout.txt` (read 2026-11-27): transaction codes 23 (checking credit prenote) and 33 (savings credit prenote), the record layouts, and the padding rule "lines of 9s until the line count is a multiple of 10".

Method: written by hand, field by field, with the same scratch padding script as `nacha_3_payments.txt`; the app code is not used. File made 2026-03-04 10:00 (File ID Modifier A). Two zero-dollar prenotes that settle on the next business day 2026-03-05: supplier account 111111118/1111222233 (checking, CCD batch 1) and employee account 444444442/5555666677 (savings, PPD batch 2), description PRENOTE. Identification number: the first 15 characters of the party. 8 records, then 2 lines of 94 nines.
