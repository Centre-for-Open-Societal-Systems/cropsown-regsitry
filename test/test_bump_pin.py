"""A newly published chart clears a temporary archived-platform pin."""
import hashlib
import io
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci" / "deploy"))
import bump_pin  # noqa: E402


def chart_archive(name, version, platform):
    content = (f"name: {name}\nversion: {version}\nappVersion: {platform}\n").encode()
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        item = tarfile.TarInfo(f"{name}/Chart.yaml")
        item.size = len(content)
        archive.addfile(item, io.BytesIO(content))
    return stream.getvalue()


def test_new_pin_clears_archive_platform_version():
    commit = "a" * 40
    name = "openg2p-cropsown-registry"
    version = "1.0.0-dev.26"
    payload = chart_archive(name, version, "1.3.2")
    digest = hashlib.sha256(payload).hexdigest()
    urls = {}
    base = bump_pin.RAW + commit + "/"
    archive_name = f"{name}-{version}.tgz"
    urls[base + "repository/" + archive_name] = payload
    urls[base + "repository/SHA256SUMS"] = f"{digest} *{archive_name}\n".encode()
    urls[base + bump_pin.VALUES_PATH] = b"global: {}\n"

    result = bump_pin.new_pin(commit, version, fetch=urls.__getitem__)

    assert result["registry"]["platformVersion"] == "1.3.2"
    assert "archivePlatformVersion" not in result["registry"]
