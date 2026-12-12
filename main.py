import sys
import os
import re
import time
import json
import subprocess
import argparse
import requests
import apkmirror
from functools import cmp_to_key

from apkmirror import Version, Variant
from utils import download, patch_apk, merge_apk
from download_bins import download_apkeditor, download_reseam_cli

# Release index maintained by `reseam release patches` in the upstream repository.
PATCH_INDEX_URL = (
    "https://github.com/anddea/revanced-patches/releases/latest/download/patches.json"
)

# Convert process exit calls by external libraries to an exception so they can be safely caught
class ProcessExitException(BaseException): pass
def prevent_exit(code=0):
    raise ProcessExitException(f"Process exit prevented! (exit code {code})")
    
sys.exit = prevent_exit
os._exit = prevent_exit

# Print fatal error message to stderr and terminate safely
def panic(msg):
    print(f"  -> [FATAL] {msg}", file=sys.stderr)
    raise ProcessExitException(msg)

# Compare version strings including prereleases numerically; returns True if v1 is newer than v2
def version_greater(v1: str | None, v2: str | None) -> bool:
    if not v1: return False
    if not v2: return True
    def normalize(v: str):
        v = v.lstrip('v')
        parts = v.split('-', 1)
        main_part = parts[0]
        prerelease_part = parts[1] if len(parts) > 1 else ""
        main_nums = [int(n) for n in re.findall(r'\d+', main_part)[:3]]
        while len(main_nums) < 3: main_nums.append(0)
        pre_parts = [int(p) if p.isdigit() else p for p in re.split(r'(\d+)', prerelease_part) if p]
        return main_nums, pre_parts

    nums1, pre1 = normalize(v1)
    nums2, pre2 = normalize(v2)

    for i in range(3):
        if nums1[i] != nums2[i]: return nums1[i] > nums2[i]

    if not pre1 and pre2: return True
    if pre1 and not pre2: return False
    for p1, p2 in zip(pre1, pre2):
        if p1 != p2:
            return p1 > p2 if type(p1) == type(p2) else str(p1) > str(p2)
    return len(pre1) > len(pre2)

# Retrieve repository release history, sort by version string, and return the latest Stable and Pre-release
def get_latest_releases(repo: str) -> dict:
    print(f"  -> Fetching release history for {repo}...")
    cmd = ["gh", "api", f"repos/{repo}/releases?per_page=30"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        releases = json.loads(result.stdout)
    except Exception as e:
        print(f"  -> [WARNING] Failed to fetch releases for {repo}: {e}")
        return {"stable": None, "pre": None}

    valid_stable = []
    valid_pre = []

    for r in releases:
        tag = r.get("tag_name")
        is_pre = r.get("prerelease", False)

        if is_pre:
            valid_pre.append(tag)
        else:
            valid_stable.append(tag)

    def cmp_versions(v1, v2):
        if v1 == v2: return 0
        return 1 if version_greater(v1, v2) else -1

    if valid_stable:
        valid_stable.sort(key=cmp_to_key(cmp_versions), reverse=True)
    if valid_pre:
        valid_pre.sort(key=cmp_to_key(cmp_versions), reverse=True)

    return {
        "stable": valid_stable[0] if valid_stable else None,
        "pre": valid_pre[0] if valid_pre else None
    }

# Create a GitHub release or append assets to an existing release
def publish_github_release(tag_name: str, files: list, message: str, title: str, is_prerelease: bool):
    print(f"  -> Attempting to publish/upload to {tag_name}...")
    check_cmd = ["gh", "release", "view", tag_name]
    res = subprocess.run(check_cmd, capture_output=True)
    
    if res.returncode == 0:
        print("  -> Release already exists! Uploading assets to the existing release...")
        subprocess.run(["gh", "release", "upload", tag_name] + files + ["--clobber"], check=True)
    else:
        print("  -> Creating new release...")
        cmd_create = ["gh", "release", "create", tag_name] + files + ["-t", title, "-n", message]
        if is_prerelease: cmd_create.append("--prerelease")
        try:
            subprocess.run(cmd_create, check=True)
        except subprocess.CalledProcessError:
            print("  -> Create failed (likely race condition). Falling back to upload...")
            subprocess.run(["gh", "release", "upload", tag_name] + files + ["--clobber"], check=True)

# Build a list of candidate patch-index URLs, newest release first.
# Reseam attaches patches.json to every release, including pre-releases.
def patch_index_urls() -> list:
    urls = []

    cmd = ["gh", "api", "repos/anddea/revanced-patches/releases?per_page=30"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        releases = json.loads(result.stdout)
        candidates = []

        for release in releases:
            asset = next(
                (a for a in release.get("assets", []) if a.get("name") == "patches.json"),
                None,
            )
            if asset:
                candidates.append((release.get("tag_name") or "", asset.get("browser_download_url")))

        def cmp_tags(a, b):
            if a[0] == b[0]: return 0
            return 1 if version_greater(a[0], b[0]) else -1

        candidates.sort(key=cmp_to_key(cmp_tags), reverse=True)
        urls.extend(url for _, url in candidates)
    except Exception as e:
        print(f"  -> [WARNING] Could not query GitHub releases: {e}")

    # Fallback for environments without an authenticated `gh` CLI.
    urls.append(PATCH_INDEX_URL)
    return list(dict.fromkeys(urls))


# Fetch the release index that Reseam publishes alongside every bundle.
# It contains the bundle signer, download URL, and full patch metadata.
def fetch_patch_index() -> dict:
    last_error = None

    for url in patch_index_urls():
        print(f"  -> Fetching patch index from {url}...")
        try:
            response = requests.get(url, timeout=60)
            response.raise_for_status()
            index = response.json()
        except Exception as e:
            last_error = e
            print(f"  -> [WARNING] Failed to fetch {url}: {e}")
            continue

        if not index.get("bundle") or not index.get("releases"):
            last_error = "index is missing the bundle or releases data"
            print(f"  -> [WARNING] {url}: {last_error}")
            continue

        return index

    panic(f"Failed to fetch patch index. Error: {last_error}")


# Pick the latest Stable and Pre-release entries from the Reseam release index
def get_latest_index_releases(index: dict) -> dict:
    valid_stable = []
    valid_pre = []

    for release in index.get("releases", []):
        if not release.get("version") or not release.get("download_url"):
            continue
        if release.get("prerelease", False):
            valid_pre.append(release)
        else:
            valid_stable.append(release)

    def cmp_releases(a, b):
        if a.get("version") == b.get("version"): return 0
        return 1 if version_greater(a.get("version"), b.get("version")) else -1

    if valid_stable:
        valid_stable.sort(key=cmp_to_key(cmp_releases), reverse=True)
    if valid_pre:
        valid_pre.sort(key=cmp_to_key(cmp_releases), reverse=True)

    return {
        "stable": valid_stable[0] if valid_stable else None,
        "pre": valid_pre[0] if valid_pre else None,
    }


# Build a GitHub tag from the version recorded in the release index
def index_release_tag(release: dict | None) -> str | None:
    if not release:
        return None
    version = release.get("version", "")
    return version if version.startswith("v") else f"v{version}"


# Convert Reseam patch metadata into the compatiblePackages structure used by the pipeline
def normalize_patches(patches: list) -> list:
    normalized = []

    for patch in patches:
        compatibility = patch.get("compatibility") or {}
        compatible_packages = []

        if compatibility.get("kind") == "packages":
            for entry in compatibility.get("packages", []):
                compatible_packages.append({
                    "name": entry.get("package", ""),
                    "versions": entry.get("versions", []),
                })

        normalized.append({
            "id": patch.get("id", ""),
            "name": patch.get("name", ""),
            "hidden": bool(patch.get("hidden")),
            "compatiblePackages": compatible_packages,
        })

    return normalized


# Extract supported APK versions for target app, sorting the 5 most recent in ascending order
def get_supported_versions(patches_list: list, package_name: str) -> list:
    versions_set = set()
    for patch in patches_list:
        compat = patch.get("compatiblePackages")
        if isinstance(compat, dict) and package_name in compat:
            if compat[package_name]: versions_set.update(compat[package_name])
        elif isinstance(compat, list):
            for pkg in compat:
                if isinstance(pkg, dict) and pkg.get("name") == package_name:
                    if pkg.get("versions"): versions_set.update(pkg.get("versions"))

    def parse_ver(v):
        return [int(x) for x in re.findall(r'\d+', v)]
    
    sorted_versions = sorted(list(versions_set), key=parse_ver)
    return sorted_versions[-5:]


# Scrape APKMirror to retrieve downloadable Variant for specified version
def get_target_apk_variant(base_url: str, target_version: str, app_id: str) -> tuple[Version | None, Variant | None]:
    if not target_version: return None, None
    slug_version = target_version.replace('.', '-')
    urls_to_try = [f"{base_url}{app_id}-{slug_version}-release/", f"{base_url}{app_id}-{slug_version}/"]
    
    variants = []
    target_v = None
    for url in urls_to_try:
        target_v = Version(version=target_version, link=url)
        try:
            variants = apkmirror.get_variants(target_v)
            if variants: break
        except BaseException: 
            time.sleep(1)
            continue

    if not variants: return None, None

    for variant in variants:
        if variant.is_bundle:
            arch = variant.architecture.lower()
            if "universal" in arch or "arm64" in arch or "nodpi" in arch: return target_v, variant
    for variant in variants:
        if not variant.is_bundle:
            arch = variant.architecture.lower()
            if "nodpi" in arch or "universal" in arch or "arm64" in arch: return target_v, variant
    return None, None


# Apply every patch that Reseam considers compatible with this app version
def build_target_apk(cli: str, bundle: str, trust: str, target_name: str, version: str, input_apk: str):
    output_apk = f"{target_name}-rvx-v{version}.apk"
    print(f"  -> Building {output_apk} (Force applying ALL compatible patches via Reseam)...")

    patch_apk(
        cli,
        bundle,
        input_apk,
        trust=trust,
        out=output_apk,
        preset="all",
        leave_out_failed=True,
    )

    if not os.path.exists(output_apk): panic(f"Failed to build {output_apk}")
    print(f"  -> [SUCCESS] {output_apk} successfully built!")
    return output_apk


# Clean up build environment by removing unnecessary temporary files and past APKs
def clean_workspace():
    for f in [
        "youtube_base.apk", "youtube_base.apkm", "youtube_base_merged.apk",
        "ytmusic_base.apk", "ytmusic_base.apkm", "ytmusic_base_merged.apk",
        "bins/patches.reseam", "bins/patches.mpp",
    ]:
        if os.path.exists(f): os.remove(f)
    for f in os.listdir("."):
        if f.endswith(".apk") and "rvx-v" in f: os.remove(f)


# Try supported versions starting from newest, fallback to older versions if blocked
def download_with_fallback(app_id: str, base_url: str, supported_versions: list):
    for version in reversed(supported_versions): 
        print(f"\n  -> [FALLBACK ROUTINE] Trying to fetch v{version} for {app_id}...")
        v, variant = get_target_apk_variant(base_url, version, app_id)
        if not variant:
            print(f"  -> [SKIP] No valid variants found for v{version}. Trying older version...")
            continue

        ext = ".apkm" if variant.is_bundle else ".apk"
        filename = f"{app_id.replace('-', '')}_base"
        filepath = f"{filename}{ext}"

        if os.path.exists(filepath): os.remove(filepath)

        try:
            apkmirror.download_apk(variant, path=filepath)
            if os.path.exists(filepath):
                print(f"  -> [SUCCESS] Successfully downloaded base APK for v{version}!")
                if variant.is_bundle:
                    merge_apk(filepath)
                    return f"{filename}_merged.apk", version
                else:
                    return filepath, version
        except BaseException as e: 
            print(f"  -> [BLOCKED] Download failed for v{version}: {e}")
            if os.path.exists(filepath): os.remove(filepath)
            print("  -> Retrying with an older supported version...")
            time.sleep(3) 
            continue

    return None, None


# Pipeline process for fetching patches, downloading APK, applying patches, and creating GitHub release
def process(tag: str, is_pre: bool, target_app: str, release: dict, bundle_info: dict):
    print(f"\n=======================================================")
    print(f"INITIATING BUILD PIPELINE FOR: {tag} ({target_app.upper()})")
    print(f"=======================================================")

    clean_workspace()

    print("\n[STEP 3] Downloading patch bundle & CLI...")
    bundle_path = "bins/patches.reseam"
    download(release["download_url"], bundle_path, use_scraper=False)
    download_apkeditor()
    cli = download_reseam_cli()

    trust = bundle_info.get("public_key")
    if not trust:
        panic("Patch index does not include the bundle signer's public key.")

    patches_list = normalize_patches(release.get("patches", []))
    if not patches_list:
        panic("Patch list in the release index is empty!")
    print(f"  -> Successfully loaded {len(patches_list)} patches metadata.")

    yt_url = "https://www.apkmirror.com/apk/google-inc/youtube/"
    ytm_url = "https://www.apkmirror.com/apk/google-inc/youtube-music/"

    outputs = []
    included_apps_text = []

    if target_app in ["youtube", "all"]:
        print("\n[YOUTUBE] Fetching target versions...")
        yt_versions = get_supported_versions(patches_list, "com.google.android.youtube")
        print(f"  -> Discovered versions: {yt_versions}")
        
        yt_input, final_yt_ver = download_with_fallback("youtube", yt_url, yt_versions)
        if yt_input and final_yt_ver:
            try:
                out = build_target_apk(cli, bundle_path, trust, "youtube", final_yt_ver, yt_input)
                outputs.append(out)
                included_apps_text.append(f"YouTube v{final_yt_ver}")
            except BaseException as e: 
                print(f"  -> [WARNING] YouTube build failed: {e}")
        else:
            print("  -> [FATAL] All fallback attempts failed for YouTube.")

    if target_app in ["ytmusic", "all"]:
        print("\n[YT MUSIC] Fetching target versions...")
        ytm_versions = get_supported_versions(patches_list, "com.google.android.apps.youtube.music")
        print(f"  -> Discovered versions: {ytm_versions}")
        
        ytm_input, final_ytm_ver = download_with_fallback("youtube-music", ytm_url, ytm_versions)
        if ytm_input and final_ytm_ver:
            try:
                out = build_target_apk(cli, bundle_path, trust, "ytmusic", final_ytm_ver, ytm_input)
                outputs.append(out)
                included_apps_text.append(f"YouTube Music v{final_ytm_ver}")
            except BaseException as e: 
                print(f"  -> [WARNING] YT Music build failed: {e}")
        else:
            print("  -> [FATAL] All fallback attempts failed for YT Music.")

    if not outputs:
        panic("No APKs were built. Aborting release.")

    print(f"\n[STEP 8] Publishing release to GitHub...")
    apps_str = "\n".join(included_apps_text)
    message = (
        f"Changelogs:\n[Anddea Patches {tag}](https://github.com/anddea/revanced-patches/releases/tag/{tag})"
        f"\n\n### Included Apps:\n{apps_str}"
        "\n\n> **Note:** Reseam uses a new ECDSA signing key. If you are updating from an older Morphe-based build, uninstall it first."
    )
    
    publish_github_release(tag, outputs, message, f"RVX {tag}", is_pre)
    print("  -> [DONE] Release successfully published!")


# Parse arguments, compare upstream and local repository versions, and trigger build if updates exist
def main():
    parser = argparse.ArgumentParser(description="RVX Auto Builder")
    parser.add_argument("--app", choices=["youtube", "ytmusic", "all"], default="all", help="Which app to build")
    args = parser.parse_args()

    repo_url = "monsivamon/revanced_extended_anddea-apk"
    upstream_repo = "anddea/revanced-patches"

    print(f"\n[STEP 1] Fetching release history... (Mode: {args.app.upper()})")
    index = fetch_patch_index()
    upstream_index = get_latest_index_releases(index)
    upstream_stable_tag = index_release_tag(upstream_index["stable"])
    upstream_pre_tag = index_release_tag(upstream_index["pre"])
    my_repo = get_latest_releases(repo_url)

    print(f"\n[VERSION INFO]")
    print(f"  -> Upstream ({upstream_repo}):")
    print(f"     - Stable: {upstream_stable_tag or 'None'}")
    print(f"     - Pre-release: {upstream_pre_tag or 'None'}")
    print(f"  -> My Repo ({repo_url}):")
    print(f"     - Stable: {my_repo['stable'] or 'None'}")
    print(f"     - Pre-release: {my_repo['pre'] or 'None'}")

    print("\n[STEP 2] Verifying build history for updates...")
    build_targets = []

    if upstream_stable_tag and version_greater(upstream_stable_tag, my_repo["stable"]):
        print(f"  -> [NEW UPDATE] Stable: {my_repo['stable']} -> {upstream_stable_tag}")
        build_targets.append({
            "tag": upstream_stable_tag,
            "is_pre": False,
            "release": upstream_index["stable"],
        })

    if upstream_pre_tag and version_greater(upstream_pre_tag, my_repo["pre"]):
        print(f"  -> [NEW UPDATE] Pre-release: {my_repo['pre']} -> {upstream_pre_tag}")
        build_targets.append({
            "tag": upstream_pre_tag,
            "is_pre": True,
            "release": upstream_index["pre"],
        })

    if not build_targets:
        print("  -> [EXIT] No new updates found. Skipping build.")
        return

    for target in build_targets:
        try:
            process(target["tag"], target["is_pre"], args.app, target["release"], index["bundle"])
        except ProcessExitException:
            pass

if __name__ == "__main__":
    main()