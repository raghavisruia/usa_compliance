# Golden file: MICR line of a business check (US-CHK-05)

Source: SRC-BNK-10, ANSI X9.100-160-1 (check layout and MICR line), a purchased standard. It is not stored.

Method: the line of a fictitious test account (routing number 123456780, on-us field 1234567890, check 004517), written by hand in the order of a business check: the auxiliary on-us field with the check number, the transit field with the routing number, and the on-us field with the account number. The E-13B symbols are the Unicode characters ⑈ (on-us, U+2448) and ⑆ (transit, U+2446).

PROVISIONAL: the field order and the symbols follow the general practice of US business checks. The exact field positions and spacing of the line (and the E-13B font) come from ANSI X9.100-160-1, which the owner buys in step X3. Check this file and `checks.PROVISIONAL_MICR_CSS` against the standard then.

Step: X3
