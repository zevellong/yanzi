"""Yanzi CLI package."""


def version():
    """Report the source checkout's version or the installed distribution's."""
    from pathlib import Path

    manifest = Path(__file__).resolve().parents[1] / "pyproject.toml"
    if manifest.is_file():
        import tomllib

        with manifest.open("rb") as stream:
            project = tomllib.load(stream).get("project", {})
        if project.get("name") == "yanzi":
            return project["version"]

    from importlib.metadata import version as package_version

    return package_version("yanzi")
