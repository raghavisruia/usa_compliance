"""Each extractor reads its stored source sample and gives the facts of the source (MNT-03).

The stored source files are the samples: fixed files with a SHA-256 in the manifest. The tests read
the extractor output, not the shipped data files. Gate check 8 compares the output with the
shipped files byte for byte.
"""

import json
import os
import subprocess
import sys
import tempfile

from frappe.tests import UnitTestCase

from usa_compliance import sources
from usa_compliance.tests.utils import source

REPO = os.path.dirname(sources.APP_PATH)


def extract(source_id):
	"""Run scripts/extract/<source_id>.py into a temporary folder and return the rows it wrote."""
	return extract_file(source_id)["rows"]


def extract_file(source_id):
	"""Run scripts/extract/<source_id>.py into a temporary folder and return the file it wrote."""
	with tempfile.TemporaryDirectory() as out:
		result = subprocess.run(
			[sys.executable, "-I", os.path.join(REPO, "scripts", "extract", f"{source_id}.py"), "--out", out],
			capture_output=True,
			text=True,
		)
		if result.returncode != 0:
			raise AssertionError(result.stderr)
		written = sorted(os.path.join(root, f) for root, _d, files in os.walk(out) for f in files)
		with open(written[0]) as built:
			return json.load(built)


class TestExtractors(UnitTestCase):
	@source("SRC-STL-04")
	def test_usps_state_codes(self):
		rows = {r["code"]: r for r in extract("SRC-STL-04")}
		self.assertEqual(rows["CO"]["name"], "Colorado")
		self.assertEqual(rows["AE"]["kind"], "military")
		self.assertEqual(sum(1 for r in rows.values() if r["in_app_list"]), 59)
		self.assertFalse(rows["PW"]["in_app_list"])

	@source("SRC-STL-05")
	def test_usps_zip_format(self):
		patterns = [r["pattern"] for r in extract("SRC-STL-05")]
		self.assertEqual(patterns, [r"^\d{5}$", r"^\d{5}-\d{4}$"])

	@source("SRC-IRS-92")
	def test_ein_prefixes(self):
		prefixes = {r["prefix"]: r["locations"] for r in extract("SRC-IRS-92")}
		self.assertIn("Andover", prefixes["10"])
		self.assertIn("Internet", prefixes["20"])
		self.assertNotIn("07", prefixes)

	@source("SRC-IRS-93")
	def test_itin_format(self):
		ranges = [(r["from"], r["to"]) for r in extract("SRC-IRS-93")]
		self.assertEqual(ranges, [(50, 65), (70, 88), (90, 92), (94, 99)])

	@source("SRC-ITR-01", "SRC-ITR-02", "SRC-ITR-03", "SRC-ITR-04")
	def test_tax_classifications(self):
		forms = {r["classification"]: r["return_form"] for r in extract("SRC-ITR-01")}
		self.assertEqual(forms["S corporation"], "Form 1120-S")
		self.assertEqual(forms["Sole proprietorship"], "Schedule C (Form 1040)")


class TestPayeeTaxExtractors(UnitTestCase):
	@source("SRC-IRS-09")
	def test_w9_form(self):
		data = extract_file("SRC-IRS-09")
		self.assertEqual(
			[r["classification"] for r in data["rows"]],
			[
				"Individual/sole proprietor",
				"C corporation",
				"S corporation",
				"Partnership",
				"Trust/estate",
				"LLC",
				"Other",
			],
		)
		self.assertEqual([r["code"] for r in data["tables"]["llc_codes"]], ["C", "S", "P"])
		self.assertEqual(data["tables"]["backup_withholding"][0]["rate_percent"], 24)
		certification = [r["text"] for r in data["tables"]["certification"]]
		self.assertEqual(len(certification), 5)
		self.assertTrue(certification[0].startswith("Under penalties of perjury"))
		self.assertTrue(certification[2].startswith("2. I am not subject to backup withholding"))

	@source("SRC-IRS-10", "SRC-IRS-11")
	def test_w8_expiry_rule(self):
		rows = {r["form"]: r for r in extract("SRC-IRS-10")}
		self.assertEqual(set(rows), {"W-8BEN", "W-8BEN-E"})
		self.assertEqual({r["expires_after_years"] for r in rows.values()}, {3})

	@source("SRC-IRS-21")
	def test_tin_matching_format(self):
		data = extract_file("SRC-IRS-21")
		self.assertEqual([r["code"] for r in data["rows"]], list(range(9)))
		self.assertEqual(data["rows"][0]["meaning"], "Name/TIN combination matches IRS records")
		bulk = data["tables"]["bulk_file"][0]
		self.assertEqual((bulk["delimiter"], bulk["name_length"], bulk["max_records"]), (";", 40, 100000))
		self.assertEqual(bulk["tin_types"], {"EIN": 1, "SSN": 2, "Unknown": 3})

	@source("SRC-IRS-22")
	def test_b_notice_rules(self):
		rows = {r["rule"]: (r["days"], r["kind"]) for r in extract("SRC-IRS-22")}
		self.assertEqual(rows["send_b_notice"], (15, "business"))
		self.assertEqual(rows["begin_backup_withholding"], (30, "business"))
		self.assertEqual(rows["stop_backup_withholding"], (30, "calendar"))

	@source("SRC-BNK-12")
	def test_ofac_sdn_format(self):
		data = extract_file("SRC-BNK-12")
		files = {r["file"]: r for r in data["rows"]}
		self.assertEqual(files["SDN.CSV"]["columns"][:4], ["ent_num", "SDN_Name", "SDN_Type", "Program"])
		self.assertEqual(files["ALT.CSV"]["columns"][3], "alt_name")
		self.assertEqual(data["tables"]["null"][0]["value"], "-0-")

	@source("SRC-STL-06")
	def test_california_nonresident_withholding(self):
		row = extract("SRC-STL-06")[0]
		self.assertEqual((row["state"], row["rate_percent"], row["threshold"]), ("CA", 7, 1500))


class TestInformationReturnExtractors(UnitTestCase):
	@source("SRC-IRS-01", "SRC-IRS-02", "SRC-IRS-04")
	def test_box_lists_of_the_forms(self):
		data = extract_file("SRC-IRS-01")
		boxes = {(r["form"], r["box"]): r["label"] for r in data["rows"]}
		self.assertEqual(boxes[("1099-NEC", "1a")], "Nonemployee compensation")
		self.assertEqual(boxes[("1099-NEC", "1d")], "Overtime compensation")
		self.assertEqual(boxes[("1099-NEC", "3")], "Excess golden parachute payments")
		self.assertEqual(boxes[("1099-MISC", "13a")], "Cash tips")
		self.assertEqual(boxes[("1099-MISC", "14")], "Overtime compensation")
		self.assertEqual(boxes[("1099-INT", "1")], "Interest income")
		omb = {c["form"]: c["omb"] for c in data["tables"]["copy_b"]}
		self.assertEqual(omb, {"1099-NEC": "1545-0116", "1099-MISC": "1545-0115", "1099-INT": "1545-0112"})

	@source("SRC-IRS-90")
	def test_iris_csv_template_columns(self):
		rows = {r["form"]: r for r in extract("SRC-IRS-90")}
		nec = [c["name"] for c in rows["1099-NEC"]["columns"]]
		self.assertEqual(nec[:3], ["Form Type", "Tax Year", "Payer TIN Type"])
		self.assertIn("Box 1 - Nonemployee Compensation", nec)
		self.assertEqual(rows["1099-NEC"]["tax_year"], 2025)
		self.assertIn("1042-S", rows)

	@source("SRC-IRS-15")
	def test_iris_portal_limits(self):
		data = extract_file("SRC-IRS-15")
		limits = {r["limit"]: r["value"] for r in data["rows"]}
		self.assertEqual(limits, {"records_per_file": 250, "forms_per_submission": 100})
		self.assertNotIn("MO", [r["state"] for r in data["tables"]["cfsf_states"]])

	@source("SRC-IRS-16")
	def test_cfsf_states_of_pub_5718(self):
		rows = {r["state"]: r for r in extract("SRC-IRS-16")}
		self.assertEqual(len(rows), 33)
		self.assertIn("note", rows["MO"])

	@source("SRC-IRS-05")
	def test_pub_1099_rules(self):
		data = extract_file("SRC-IRS-05")
		self.assertEqual(data["tables"]["tcc"][0]["business_days"], 45)
		self.assertEqual(len(data["rows"]), 7)
		self.assertEqual(data["tables"]["posting"][0]["available_until"], "10-15")

	@source("SRC-IRS-06")
	def test_form_1096_codes(self):
		data = extract_file("SRC-IRS-06")
		codes = {r["form"]: r["code"] for r in data["tables"]["type_codes"]}
		self.assertEqual(codes, {"1099-MISC": "95", "1099-NEC": "71", "1099-INT": "92"})

	@source("SRC-IRS-07")
	def test_form_945_line_2(self):
		self.assertEqual(
			extract("SRC-IRS-07")[0],
			{"line": "2", "label": "Backup withholding", "source": "SRC-IRS-07 f945.pdf page 1 line 2"},
		)

	@source("SRC-IRS-08")
	def test_form_1042s_codes(self):
		rows = {(r["kind"], r["code"]) for r in extract("SRC-IRS-08")}
		self.assertIn(("income", "17"), rows)
		self.assertIn(("ch3_exemption", "04"), rows)
		self.assertIn(("ch3_status", "16"), rows)

	@source("SRC-BNK-01")
	def test_nacha_record_layouts(self):
		"""ACH-02: each record covers 94 positions; the codes and the prenote lead of the excerpt."""
		data = extract_file("SRC-BNK-01")["tables"]
		rules = {r["key"]: r["value"] for r in data["rules"]}
		self.assertEqual((rules["record_length"], rules["blocking_factor"]), (94, 10))
		self.assertEqual(rules["prenote_lead_business_days"], 3)
		for record in (
			"file_header",
			"batch_header",
			"entry",
			"entry_web",
			"addenda",
			"batch_control",
			"file_control",
		):
			fields = [f for f in data["fields"] if f["record"] == record]
			self.assertEqual(sum(f["length"] for f in fields), 94, record)
		header = {f["field"]: f for f in data["fields"] if f["record"] == "file_header"}
		self.assertEqual(
			(header["record_size"]["constant"], header["blocking_factor"]["constant"]), ("094", "10")
		)
		self.assertEqual(header["immediate_destination"]["kind"], "RB")
		codes = {
			(c["account_type"], c["direction"], c["prenote"]): c["code"] for c in data["transaction_codes"]
		}
		self.assertEqual(codes[("Checking", "credit", False)], "22")
		self.assertEqual(codes[("Savings", "credit", True)], "33")
		self.assertEqual({c["code"] for c in data["service_class_codes"]}, {"200", "220", "225"})

	@source("SRC-BNK-11")
	def test_positive_pay_presets(self):
		"""PP-02: five public presets; First Horizon positions from its page 25, Truist from its page 1."""
		data = extract_file("SRC-BNK-11")["tables"]
		presets = {p["preset"]: p for p in data["presets"]}
		self.assertEqual(
			{k: (p["issue_code"], p["void_code"]) for k, p in presets.items()},
			{
				"huntington_delimited": ("IS", "CN"),
				"synovus_delimited": ("I", "V"),
				"first_horizon_fixed": ("I", "V"),
				"truist_fixed": ("C", "V"),
				"first_citizens_csv": ("I", "V"),
			},
		)
		# Truist page 1 (DEC-210): positions 1, 2-14, 15-24, 25-34, 35-40, 41-120
		truist = [
			(f["field"], f["start"], f["length"]) for f in data["fields"] if f["preset"] == "truist_fixed"
		]
		self.assertEqual(
			truist,
			[
				("record_type", 1, 1),
				("account_number", 2, 13),
				("check_number", 15, 10),
				("amount", 25, 10),
				("issue_date", 35, 6),
				("payee", 41, 80),
			],
		)
		self.assertEqual(presets["truist_fixed"]["amount_format"], "Implied decimal")
		# First Citizens page 27: eight CSV fields; the amount carries the decimal point (DEC-210)
		citizens = [f["field"] for f in data["fields"] if f["preset"] == "first_citizens_csv"]
		self.assertEqual(
			citizens,
			[
				"bank_code",
				"routing_number",
				"account_number",
				"record_type",
				"amount",
				"issue_date",
				"check_number",
				"payee",
			],
		)
		self.assertEqual(presets["first_citizens_csv"]["amount_format"], "Decimal")
		# Synovus sets no codes: the client maps the file, so I and V are the app's choice
		self.assertTrue(presets["synovus_delimited"]["codes_source"].startswith("app choice"))
		self.assertIn("bank-set", presets["first_horizon_fixed"]["codes_source"])
		# Huntington page 2: serial number at most 10 digits, payee at most 80 characters
		huntington = {
			f["field"]: f.get("length") for f in data["fields"] if f["preset"] == "huntington_delimited"
		}
		self.assertEqual((huntington["check_number"], huntington["payee"]), (10, 80))
		# First Horizon: the date of a void record is the void date (page 19)
		self.assertEqual(
			{k: p["void_record_date"] for k, p in presets.items()},
			{
				"huntington_delimited": "Issue date",
				"synovus_delimited": "Issue date",
				"first_horizon_fixed": "Void date",
				"truist_fixed": "Issue date",
				"first_citizens_csv": "Issue date",
			},
		)
		fh = [
			(f["field"], f["start"], f["length"])
			for f in data["fields"]
			if f["preset"] == "first_horizon_fixed"
		]
		self.assertEqual(fh[0], ("bank_code", 1, 8))
		self.assertEqual(fh[-1], ("payee", 82, 80))
