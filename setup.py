"""Packaging shim: everything static lives in pyproject.toml except the package layout.

The web UI is kept in the top-level ``template/`` directory (not under ``knowledge_portal/``) and is
shipped as the package ``knowledge_portal._ui`` via ``package_dir``. This mapping is honoured by
regular wheels, sdists and editable installs alike. Sub-packages of ``knowledge_portal`` are discovered
automatically so new modules are never forgotten.
"""

from setuptools import find_namespace_packages, setup

packages = find_namespace_packages(
    include=["knowledge_portal", "knowledge_portal.*"],
    exclude=["knowledge_portal.template", "knowledge_portal.template.*"],
)
packages.append("knowledge_portal._ui")
# Sub-directories of the UI are declared too (their files are covered by package-data in pyproject.toml);
# generated data directories are never shipped.
packages += [
    "knowledge_portal._ui." + name
    for name in find_namespace_packages(where="template", exclude=["data", "data.*", "views.data", "views.data.*"])
]

setup(
    packages=packages,
    package_dir={"knowledge_portal._ui": "template"},
)
