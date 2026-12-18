#!/bin/sh
# build-env.sh <dir with vendor/ and system/> <gnss-root.tar.gz> <target.tar.gz>
# Build the Android environment for the fingerprint (Trusty loader, Goodix service) from the factory image.
# The base (bionic, service manager) is the environment of oriole-gnss (its private root tarball, second argument).
# The Android parts are proprietary: use them privately only, never publish them. Needs the Android NDK
# (r27c); point NDK_CC at its aarch64-linux-android30-clang if that is not on the PATH.
#
# The result (a tarball with a root/ directory) is extracted to /usr/lib/oriole-fingerprint by the private package.
set -eu
H=$(cd "$(dirname "$0")" && pwd); Q=$(cd "$1" && pwd); G=$(readlink -f "$2"); Z=$(readlink -f "$3")
CC=${NDK_CC:-aarch64-linux-android30-clang}
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir "$T/g" "$T/root"; tar -xzf "$G" -C "$T/g"
W=$(dirname "$(find "$T/g" -maxdepth 3 -type d -name apex | head -1)")
cp -a "$W/apex" "$W/system" "$W/vendor" "$T/root/"
cd "$T/root"
rm -rf vendor/bin vendor/etc/gnss vendor/firmware
mkdir -p vendor/bin/hw vendor/lib64 vendor/firmware vendor/etc/vintf system/etc/vintf dev proc sys data
for p in trusty_apploader toybox_vendor hw/android.hardware.biometrics.fingerprint-service.goodix; do
    install -m755 "$Q/vendor/bin/$p" vendor/bin/$p
done
install -m644 "$Q/vendor/firmware/g6.app" vendor/firmware/
$CC -O2 -Wall -o vendor/bin/fp-bridge "$H/fp-bridge.c" -ldl
$CC -O2 -Wall -shared -fPIC -Wl,-soname,libfpprop.so -o vendor/lib64/libfpprop.so "$H/libfpprop.c"
# servicemanager names this path as its loader
mkdir -p system/bin/bootstrap; ln -sf /system/bin/linker64 system/bin/bootstrap/linker64
# services that the service manager should accept: only these
cat > vendor/etc/vintf/manifest.xml <<'X'
<manifest version="9.0" type="device" target-level="7">
    <hal format="aidl">
        <name>android.hardware.biometrics.fingerprint</name>
        <version>3</version>
        <fqname>IFingerprint/default</fqname>
    </hal>
    <hal format="aidl">
        <name>android.hardware.power</name>
        <fqname>IPower/default</fqname>
    </hal>
    <hal format="aidl">
        <name>com.google.hardware.pixel.display</name>
        <version>4</version>
        <fqname>IDisplay/default</fqname>
    </hal>
</manifest>
X
cat > system/etc/vintf/manifest.xml <<'X'
<manifest version="9.0" type="framework">
    <hal format="aidl">
        <name>android.frameworks.sensorservice</name>
        <fqname>ISensorManager/default</fqname>
    </hal>
</manifest>
X
# libbinder_ndk belongs to system: the vendor version would talk to /dev/vndbinder
rm -f vendor/lib64/libbinder.so; install -m644 "$Q/system/system/lib64/libbinder.so" system/lib64/
# libraries: pull in everything that is needed; first from vendor, otherwise from system (LLNDK)
new=1
while [ $new = 1 ]; do
    new=0
    for l in $(find . -type f \( -path './vendor/*' -o -path './system/*' \) -exec readelf -d {} + 2>/dev/null | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p' | sort -u); do
        [ -e vendor/lib64/$l ] || [ -e system/lib64/$l ] || [ -L system/lib64/$l ] && continue
        if [ -f "$Q/vendor/lib64/$l" ]; then install -m644 "$Q/vendor/lib64/$l" vendor/lib64/$l; new=1
        elif [ -f "$Q/system/system/lib64/$l" ]; then install -m644 "$Q/system/system/lib64/$l" system/lib64/$l; new=1
        else echo "missing: $l" >&2; fi
    done
done
tar --sort=name --mtime='2026-01-01 00:00Z' --owner=0 --group=0 --numeric-owner -cf - -C "$T" root | gzip -n9 > "$Z"
ls -la "$Z"
