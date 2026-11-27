"""Bank statements of US banks (BNK-02): the meaning of the BAI2 type codes for core C9.

Core reads the structure of a BAI2 file; this hook gives the meaning of each type code from the
BAI specification (SRC-BNK-06, data/bai2_type_codes.json): the transaction (CR, DB, NA), the
balance that a status code gives, and the paid cheque code (475).
"""

from usa_compliance.sources import load_data

# SRC: SRC-BNK-06 cash_management_2005.pdf.pages.txt Appendix A (data/bai2_type_codes.json)


def bai2_type_codes() -> dict:
	"""Hook bai2_type_codes of core: {type code: {transaction, balance, cheque_paid}}."""
	tables = load_data("bai2_type_codes")["tables"]
	codes = {
		f"{n:03d}": {"transaction": r["transaction"], "balance": None, "cheque_paid": False}
		for r in tables.get("custom_ranges") or []
		for n in range(r["start"], r["end"] + 1)
	}
	codes.update(
		{
			row["code"]: {
				"transaction": row["transaction"],
				"balance": row.get("balance"),
				"cheque_paid": bool(row.get("cheque_paid")),
			}
			for row in tables["type_codes"]
		}
	)
	return codes
