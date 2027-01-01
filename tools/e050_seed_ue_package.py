"""Create the dedicated UE package with a generated synthetic marker only."""
import os
import sys

from e050_ghcr_probe import BOOTSTRAP_KEY, basic_auth, image, keys, original, require
from e050_ue_transport import PrivateRegistry
from e050_ghcr_probe import ProbeError, digest
import json


def seed(pat):
    registry = PrivateRegistry(basic_auth(pat, "DeadFallen"), writing=True)
    require(registry.package_metadata(pat, allow_missing=True) is None,
            "UE package already exists. Inspect ACL instead of running seed again.")
    # No source paths, archive URLs or UE credentials are accepted in this phase.
    blobs, manifest = image(original(), *keys(BOOTSTRAP_KEY, os.urandom(32)))
    registry.refresh()
    registry.push(blobs, manifest, "synthetic-seed")
    registry.private_package(pat)
    first = json.loads(manifest)["layers"][0]["digest"]
    registry.check_private(digest(manifest), first)
    print("::notice::Synthetic seed is private and anonymous access was denied. Package ACL still needs owner inspection.")


if __name__ == "__main__":
    try:
        seed(os.environ.pop("E050_UE_REGISTRY_TOKEN", ""))
    except ProbeError as error:
        sys.exit(str(error))
    except Exception:
        sys.exit("UE package seed failed. Credential and transport details omitted.")
