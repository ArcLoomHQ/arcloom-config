"""Track selected distributions and their required runtime dependencies, without imports."""

from hashlib import sha256
from importlib import metadata
import re


def normalize_distribution_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def inventory(selectors, recipe, allowed):
    packages, artifacts, owners = {}, {}, {}
    required = {"arcloom-config", "arcloom", *(normalize_distribution_name(name) for name in recipe.get("requires", {}))}
    if "context" in recipe:
        required.add("arcloom-context")
    targets = {(group, name) for group, name in selectors if group != "local"}
    sources = None if allowed is None else {normalize_distribution_name(name) for name in allowed}
    locations = set()
    if targets:
        for dist in metadata.distributions():
            for entry in dist.entry_points:
                if (entry.group, entry.name) not in targets:
                    continue
                key = entry.group + "/" + entry.name
                owner = normalize_distribution_name(dist.metadata["Name"])
                match = (key, owner, dist.locate_file("").resolve())
                if match in locations:
                    continue
                locations.add(match)
                if key in owners:
                    raise ValueError(f"Ambiguous component {key}")
                if sources is not None and owner not in sources:
                    raise PermissionError(f"Unapproved component source: {owner}")
                owners[key] = owner
                required.add(owner)
        if sources is not None and len(owners) != len(targets):
            raise PermissionError("Unresolved approved entry point")
    seen = set()
    while required:
        name = required.pop()
        if name in seen:
            continue
        seen.add(name)
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        packages[name] = dist.version
        for requirement in dist.requires or ():
            if ";" not in requirement:
                match = re.match(r"[\w.-]+", requirement)
                if match:
                    required.add(normalize_distribution_name(match[0]))
        if name.startswith("arcloom") or name in owners.values():
            digest = sha256()
            for path in sorted(dist.files or (), key=str):
                if (".." in path.parts or path.is_absolute() or "__pycache__" in path.parts or
                        path.name in {"INSTALLER", "RECORD", "REQUESTED", "direct_url.json", "uv_cache.json"} or
                        path.suffix == ".pyc"):
                    continue
                if not path.locate().is_file():
                    if getattr(path, "hash", None):
                        raise ValueError(f"Missing installed component file in {name}")
                    continue
                digest.update(str(path).replace("\\", "/").encode() + b"\0")
                digest.update(sha256(path.locate().read_bytes()).digest())
            artifacts[name] = digest.hexdigest()
    return packages, artifacts, owners
