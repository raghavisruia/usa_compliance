"""Where the scripts find the official sources of a region (DEC-063).

The source files, manifest, registry and schemas live in the compliance-maintenance repository,
not in the app. A site never reads them; only the scripts (gate, extractors, checks) do.

- `$COMPLIANCE_MAINTENANCE_PATH/regions/<region>` when the variable is set,
- else `<bench>/compliance-maintenance/regions/<region>` (bench: the folder that holds `apps/`).
"""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = "COMPLIANCE_MAINTENANCE_PATH"


def maintenance_root() -> str:
	if os.environ.get(ENV):
		return os.path.abspath(os.environ[ENV])
	path = HERE
	while os.path.dirname(path) != path:
		if os.path.basename(path) == "apps":
			return os.path.join(os.path.dirname(path), "compliance-maintenance")
		path = os.path.dirname(path)
	raise SystemExit(f"No bench folder above {HERE}: set {ENV} to the compliance-maintenance folder")


def region_dir(region: str = "us") -> str:
	return os.path.join(maintenance_root(), "regions", region)


def manifest_path(region_folder: str | None = None) -> str:
	return os.path.join(region_folder or region_dir(), "manifest.json")


def registry_path(region_folder: str | None = None) -> str:
	return os.path.join(region_folder or region_dir(), "registry.yaml")


def schema_path(name: str, region_folder: str | None = None) -> str:
	"""A schema of the maintenance repository: `schemas/` two levels above the region folder."""
	root = os.path.dirname(os.path.dirname(region_folder)) if region_folder else maintenance_root()
	return os.path.join(root, "schemas", name)


def source_path(source_id: str, name: str, region_folder: str | None = None) -> str:
	return os.path.join(region_folder or region_dir(), "sources", source_id, name)
