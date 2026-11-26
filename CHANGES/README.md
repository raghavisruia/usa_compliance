# Change records (MNT-15)

One file for each applied source change: `CHANGES/<YYYY>/<change-id>.md`, for example
`CHANGES/2027/CHG-2027-0001.md`. Use `TEMPLATE.md` (the template of the maintenance engine).
The change ID has the form `CHG-<YYYY>-<NNNN>` (`change_record.schema.json`).

The release pipeline (MNT-10) builds the changelog from these files, and the in-app notice
"Tax data updated" (MNT-11) shows their "User-facing text" section to Tax Managers.
