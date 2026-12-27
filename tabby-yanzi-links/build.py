"""Package standard and opt-in local selection variants of the same plugin."""

import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

folder = Path(__file__).resolve().parent
dist = folder.parent / "dist"
dist.mkdir(exist_ok=True)
meta = json.loads((folder / "package.json").read_text())
for local in (False, True):
    suffix = "-local" if local else ""
    path = dist / f"{meta['name']}-{meta['version']}{suffix}.zip"
    with ZipFile(path, "w", ZIP_DEFLATED) as bundle:
        bundle.write(folder.parent / "LICENSE", folder.name + "/LICENSE")
        for name in ("index.js", "links.js", "selection.js", "README.md"):
            bundle.write(folder / name, folder.name + "/" + name)
        bundle.writestr(
            folder.name + "/package.json",
            json.dumps(dict(meta, localSelection=local), indent=2) + "\n",
        )
    print(path)
