"""Embed device binding and build identity; sign OTA artifacts locally after linking."""

import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path

from SCons.Script import Import

Import("env")
env = globals()["env"]
project = Path(env.subst("$PROJECT_DIR"))
target = env.subst("$PIOENV").removesuffix("_ota")
secret_name = {
    "esp_wroom": "secrets.h",
    "esp32_c6_test": "secrets_c6_device.h",
}.get(target)
if not secret_name:
    raise RuntimeError("Unknown device environment; refusing credential fallback")
uses_c6 = "FM_USE_C6_DEVICE" in str(env.get("BUILD_FLAGS", []))
if uses_c6 != (target == "esp32_c6_test"):
    raise RuntimeError("Device configuration selection does not match the hardware environment")
secret_paths = [project / "include" / secret_name]
token = None
for path in secret_paths:
    match = re.search(
        r'^\s*#define\s+FM_DEVICE_TOKEN\s+"([^"\n]+)"', path.read_text(), re.MULTILINE
    )
    if match:
        token = match.group(1)
        break
if not token:
    raise RuntimeError("Cannot determine device binding for OTA build")
application_type = env.GetProjectOption(
    "custom_application_type", env.GetProjectConfig().get("common", "application_type")
)
if application_type not in {"wifi-watcher"}:
    raise RuntimeError("Unsupported application type")
meta = {
    "application_type": application_type,
    "version": os.environ.get(
        "FM_FIRMWARE_VERSION", env.GetProjectConfig().get("common", "firmware_version")
    ),
    "build_id": str(uuid.uuid4()),
    "target": target,
    "config_id": hashlib.sha256(token.encode()).hexdigest(),
}
header = "#pragma once\n"
for key, value in meta.items():
    header += f"#define FM_OTA_{key.upper()} {json.dumps(value)}\n"
header += 'static const char kFirmwareMetadata[] = "FMOTA_META_BEGIN" '
header += json.dumps(json.dumps(meta, separators=(",", ":"))) + ' "FMOTA_META_END";\n'
(project / "include/ota_build.h").write_text(header)


def sign_image(source, target, env):
    binary = Path(env.subst("$BUILD_DIR/${PROGNAME}.bin"))
    key = Path(os.environ.get("FM_OTA_SIGNING_KEY", project / "keys/ota-signing.pem"))
    binary.with_suffix(".json").write_text(json.dumps(meta, indent=2) + "\n")
    signature = Path(str(binary) + ".sig")
    signature.unlink(missing_ok=True)
    if not key.is_file():
        print("OTA signing key missing: firmware built without a distribution signature")
        return
    subprocess.run(
        [
            "openssl",
            "dgst",
            "-sha256",
            "-sign",
            str(key),
            "-out",
            str(binary) + ".sig",
            str(binary),
        ],
        check=True,
    )
    print("Created signed OTA binary and metadata")


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", sign_image)
