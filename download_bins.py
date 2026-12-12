import os
import requests
import re
from utils import download


# Helper function to search for and download an asset matching a regular expression from a GitHub repository releases.
# Identifies and retrieves a release matching criteria (latest version, specified version, prereleases, etc.).
def download_release_asset(repo: str, regex: str, out_dir: str, filename=None, include_prereleases: bool = False, version=None):
    url = f"https://api.github.com/repos/{repo}/releases"

    # Attach Token to avoid 403 rate limit on shared runner IPs
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    response = requests.get(url, headers=headers, timeout=60)
    if response.status_code != 200:
        raise Exception(f"Failed to fetch GitHub releases for {repo} (HTTP {response.status_code})")

    # Filter whether to include prereleases
    releases = [r for r in response.json() if include_prereleases or not r.get("prerelease")]

    if not releases:
        raise Exception(f"No releases found for {repo}")

    # Filter further if a specific version is requested
    if version is not None:
        releases = [r for r in releases if r.get("tag_name") == version]

    if len(releases) == 0:
        raise Exception(f"No release found for version {version}")

    latest_release = releases[0]
    assets = latest_release.get("assets", [])

    link = None
    for i in assets:
        if re.search(regex, i["name"]):
            link = i["browser_download_url"]
            if filename is None:
                filename = i["name"]
            break

    # Safety check if matching file was not found
    if link is None:
        raise Exception(f"No asset matching regex '{regex}' found in release.")

    # Save file by calling download function from utils.py (bypass APKMirror scraper)
    download(link, f"{out_dir.lstrip('/')}/{filename}", use_scraper=False)

    return latest_release


# Downloads APKEditor.
# Used for merging multiple APKs (.apkm -> .apk).
def download_apkeditor():
    print("Downloading APKEditor...")
    download_release_asset("REAndroid/APKEditor", "APKEditor", "bins", "apkeditor.jar")


# Downloads the Reseam CLI.
# Used for patching APKs with signed .reseam bundle files.
def download_reseam_cli() -> str:
    print("Downloading Reseam CLI...")
    if os.name == "nt":
        filename = "reseam.exe"
        regex = r"^reseam-windows-x64\.exe$"
    else:
        filename = "reseam"
        regex = r"^reseam-linux-x64$"

    download_release_asset("Reseam/reseam", regex, "bins", filename)

    path = os.path.join("bins", filename)
    if os.name != "nt":
        os.chmod(path, 0o755)
    return path
