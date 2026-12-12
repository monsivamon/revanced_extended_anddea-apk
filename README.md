# YouTube & YT Music APK (Anddea RVX Patches) - Auto Builder

[![Build Status](https://github.com/monsivamon/revanced_extended_anddea-apk/actions/workflows/build.yaml/badge.svg)](https://github.com/monsivamon/revanced_extended_anddea-apk/actions)
[![Latest Release](https://img.shields.io/github/v/release/monsivamon/revanced_extended_anddea-apk)](https://github.com/monsivamon/revanced_extended_anddea-apk/releases/latest)

Automated build system for applying [Anddea's RVX](https://github.com/anddea/revanced-patches) patches to YouTube and YouTube Music using the [Reseam CLI](https://github.com/Reseam/reseam).

---

## ⚠️ Disclaimer

**App stability is NOT guaranteed.** This build system is configured to automatically apply **ALL compatible patches** for the target applications. Because it aggressively applies every supported patch without cherry-picking, unexpected bugs, conflicts, or crashes may occur. Use at your own risk.

**Note on Missing APKs:** Due to APKMirror's strict download restrictions (Cloudflare protection), an app's base APK might occasionally fail to download even after attempting older compatible versions. If a release only contains either YouTube or YouTube Music, don't worry—this is completely normal. The system automatically publishes whichever app successfully builds.

**Note on signing:** Reseam signs APKs with the ECDSA P-256 key in `reseam.p12`. Builds made before the switch to Reseam used a different signing key, so Android will refuse to update an old installation in place. Uninstall the old app once, then install the new build.

`reseam.p12` must stay in the repository so every build keeps the same signature. Its password can be overridden with the `RESEAM_KEYSTORE_PASSWORD` environment variable.

The keystore was created with an ECDSA P-256 key (Reseam does not accept RSA keys):

```shell
keytool -genkeypair -keystore reseam.p12 -storetype PKCS12 -alias jhc \
  -keyalg EC -groupname secp256r1 -sigalg SHA256withECDSA \
  -dname "CN=ReVanced" -validity 10950
```

---

## ⚠️ Requirements

To use the patched apps and log in with your Google account, you **MUST** install MicroG (GmsCore).

We highly recommend using **[MicroG-RE](https://github.com/MorpheApp/MicroG-RE)**.

The build itself needs Java 17 or newer (the workflow uses Java 21). The Reseam CLI is downloaded automatically by the pipeline.

---

## ✨ Key Features & Improvements

### 1. Force-Apply All Compatible Patches

The builder uses Reseam's `all` preset, which starts from every patch made for the target app and automatically leaves out patches made for other app versions. `--leave-out-failed` keeps the build going when an individual patch fails, matching the previous "continue on error" behaviour. This ensures you get the maximum feature set available, though it may come at the cost of stability.

### 2. Auto-Fallback Download System

To combat aggressive anti-bot measures on APKMirror (Cloudflare challenges), the builder extracts the supported APK versions directly from the Reseam patch metadata. If downloading the latest compatible version is blocked, it **automatically falls back to older compatible versions** until a successful download is achieved. This ensures the build continues even when APKMirror is being difficult.

### 3. Dynamic Patch Metadata via the Reseam Release Index

Instead of relying on fragile CLI text output or hardcoded constants, the system reads the `patches.json` release index published by the upstream repository. That index contains the bundle signer, bundle download URL, and complete patch metadata—including app package names and compatible versions. This makes the build process robust against upstream changes and eliminates the need for manual metadata maintenance.

### 4. Signed Bundles and Verified Trust

The downloaded `.reseam` bundle is verified by the Reseam CLI against the public key recorded in `patches.json`. Only patches signed by Anddea's bundle key are loaded.

### 5. Dual-Track Release System (Stable & Pre-release)

The builder independently monitors the upstream release index for both **Stable** and **Pre-release** channels. When an update is detected on either track, it automatically triggers a build and appropriately tags the resulting GitHub Release. You always have access to both the latest stable version and the bleeding-edge pre-release builds.

### 6. Daily Automation

The entire build pipeline runs automatically every day via a GitHub Actions scheduled workflow. You don't need to wait for manual updates—the system continuously checks for new patches and APK versions, ensuring you always have the latest builds available.

---

## 🔧 How It Works

1. Fetch the upstream `patches.json` release index and choose the newest stable and pre-release entries.
2. Download the signed `.reseam` patch bundle and the Reseam CLI.
3. Read patch metadata (packages and compatible versions) from the release index.
4. Download a compatible base APK from APKMirror, falling back to older versions when needed.
5. Run `reseam patch` with the `all` preset, trust the upstream signer, and sign with `reseam.p12`.
6. Publish the built APKs to GitHub Releases.

---

## 📥 Download

Get the latest pre-built APKs from the **[Releases Page](https://github.com/monsivamon/revanced_extended_anddea-apk/releases)**.

---

## 🙏 Credits

- **[anddea/revanced-patches](https://github.com/anddea/revanced-patches)** – The patch source providing all ReVanced Extended modifications.
- **[Reseam/reseam](https://github.com/Reseam/reseam)** – The Reseam engine and CLI used to patch and sign the APKs.
- **[Reseam/manager](https://github.com/Reseam/manager)** – The Reseam Manager app for on-device patching.
