# Golden files (spec section 13.3, MNT-07)

- A golden file lives in `golden/<tax_year>/`.
- Each golden file has a sidecar `<file>.source.md` with a `Source:` line (register ID, revision,
  page or section) and a `Method:` line that says how the file was built by hand from the source.
- The code under test never writes a golden file. A second agent reviews each new golden file.
- A file built from a provisional input (an owner step of spec section 15 is open) says
  `PROVISIONAL` in its sidecar, with the step.
