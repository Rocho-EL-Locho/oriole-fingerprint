# oriole-fingerprint

Fingerprint sensor of the Google Pixel 6 (`google-oriole`, Goodix G6 under the display) on Linux, using Android's own
fingerprint service and Trusty application from the stock image.

Part of the unofficial [Pixel 6 port of Nura (formerly postmarketOS)](https://github.com/Rocho-EL-Locho/pixel6-nura-postmarketos-unofficial). Issues go to the main project.

> [!IMPORTANT]
> Code and text in this repository were written largely with AI (Claude). Nura and postmarketOS
> [do not accept AI-generated contributions](https://docs.nura.eco/policies-and-processes/development/ai-policy.html):
> do not submit anything from here to them, not even in parts or rewritten, and do not ask them for help with it.
> This is not an official project of Nura, postmarketOS or Google.

## WARNING: Trusty's secure storage

Trusty keeps its secure storage in the file `persist/ss/0`. That file is bound to a **write counter in the RPMB
(replay-protected memory block) that can never be rolled back**.

- **Never restore `persist/ss` from a backup or copy it back.** After the first write the copy is worthless and the
  original is outdated; Trusty would refuse its own storage.
- **Never run the storage service (`storage.py service`) with `--real` on a copy.** Without `--real` it is a dry run
  (RPMB writes and setting the RPMB key are refused, files change only in memory); this is the default. The shipped
  `fp-storage` uses the original `persist` with `--real` on purpose.
- The Goodix program only works with an open `/dev/goodix_fp` (it keeps the clocks of USI0 and SPDMA running, which
  Trusty needs). Do not start it without.
- Never write to `efs`, `persist` or similar partitions by hand.

## What it does

```
lock screen / PAM (pam_fprintd) -> fprintd interface (net.reactivated.Fprint, D-Bus)
  -> oriole-fingerprint (src/oriole-fingerprint)
  -> fp-bridge (Android program, Binder AIDL)
  -> Goodix fingerprint service (Android, from the stock image)
  -> Trusty application g6.app (secure world)  -> sensor
```

- `src/oriole-fingerprint` implements fprintd's D-Bus interface (`fprintd.service` is replaced by an override in
  `/etc/systemd/system`). Fingers are enrolled and verified through the normal fprintd tools and Plasma's settings. It
  also reads the touchscreen to see whether a finger lies over the sensor (on Android the UdfpsController does that).
  Images and templates stay in Trusty; only numbers, names and users are kept in `/var/lib/oriole-finger/finger.json`.
- `src/fp-env` runs the Android programs isolated (own `/dev`, no mount rights, reduced capabilities) in a private
  Android root. `tools/fp-bridge.c` is the bridge that talks to Android's `IFingerprint` service and provides the services
  the Goodix service expects (`IDisplay` for the bright spot under the finger, empty `ISensorManager` and `IPower`).
  `libfpprop.so` (built from `tools/libfpprop.c`) serves Android properties from files.
- `src/unlock.py` talks to Trusty's gatekeeper and keymaster: enrolling needs an authorization token. The secret behind
  it is a random value owned by root (`/var/lib/oriole-finger/geheim.json`); who may enroll is decided by polkit.
- `src/storage.py` + `src/fp-storage` replace Android's `storageproxyd`: they serve Trusty's storage requests
  (files below `/var/lib/oriole-finger/ss`, the RPMB via `/dev/bsg`). `fp-storage` bind-mounts the original
  `persist/ss` for this service only.
- `src/haptics.py` plays the vibration patterns of Android 17 (unlock, foreign finger, enrollment step) on the CS40L25
  vibrator, with the factory calibration from `/var/lib/oriole/haptics.cal` (falls back to the old name
  `/var/lib/oriole/haptik.cal` if the new file is missing).
- `src/oriole-fingerprint-icon` (user service) shows an icon over the sensor while a finger is expected;
  `plasma/BottomIconIndicator.qml` moves the lock screen's fingerprint icon to the sensor.
- `pam/kde-fingerprint`: PAM stack without time limit and without limit on tries; after 5 failed attempts the Trusty
  application locks itself until the PIN has been entered.

`plasma/BottomIconIndicator.qml` is a **modified copy of a file from KDE's plasma-mobile** (6.8.4, copyright Devin Lin,
GPL-2.0-or-later, see the header). It is installed over KDE's file in the shell package and must be compared again after
a plasma-mobile update.

## Private parts (not included)

These files are proprietary and are **not** in this repository. Assemble them yourself and put them into a private
package:

- `/usr/lib/oriole-fingerprint/root`: a private Android root with `trusty_apploader`, `toybox_vendor`, Goodix'
  `android.hardware.biometrics.fingerprint-service.goodix`, the Trusty application `g6.app` and the libraries they need,
  taken from the official [factory image](https://developers.google.com/android/images) (`/vendor`, `/system`); the
  base (bionic, `servicemanager`) is the root of [oriole-gnss](https://github.com/Rocho-EL-Locho/oriole-gnss). Build it
  with `tools/build-env.sh` (see there; needs the Android NDK). It also contains the two helpers built from `tools/`:
  `vendor/bin/fp-bridge` and `vendor/lib64/libfpprop.so`.
- `/usr/lib/oriole-fingerprint/dummy.pol`: a SELinux policy stub that is loaded into selinuxfs so that the Android
  service manager does not get denied everything; it is derived from the stock SELinux policy.

The scripts expect both at these paths. The kernel needs the drivers of the port (Trusty IPC `/dev/trusty-ipc-dev0`,
`/dev/goodix_fp`, the RPMB as `/dev/bsg/0:0:0:49476`, the display driver's `lhbm` file for the bright spot).

## Install

```sh
make check
make install DESTDIR=/tmp/pkg        # PREFIX=/usr, LIBDIR, SYSCONFDIR are adjustable
```

Installs the programs to `/usr/lib/oriole-fingerprint/`, the system units to `/usr/lib/systemd/system` (storage, Trusty
loader and `fprintd.service` are enabled by symlink into `multi-user.target.wants`), the `fprintd.service` override to
`/etc/systemd/system/fprintd.service`, the user unit `oriole-fingerprint-icon.service` (enabled for
`graphical-session.target`), the PAM file `/etc/pam.d/kde-fingerprint` and the QML file into the Plasma mobile shell
package. Depends on `python3`, `py3-gobject3`, `py3-evdev`, `fprintd`, `fprintd-pam`, `setpriv`, `gtk4.0`,
`gtk4-layer-shell`, `breeze-icons`, plasma-mobile.

Settings: the data directory is `/var/lib/oriole-finger` (`FP_DATA`); `LEVEL` in the environment of
`fprintd.service` selects which messages of the Android programs are logged (2=all ... 6=errors, 7=crashes only);
`LOG_READS=1` makes `storage.py` log every read.

The layout of the data directory is kept from earlier versions on purpose and contains a few German names:
`finger.json` (keys `nutzer`, `finger`), `geheim.json` (keys `nutzer`, `geheim`, `griff`), `mfg_data.img`, `daten/`
(the Android `/data`) and `ss/persist`. Do not rename them.

## Turning it off

```sh
systemctl disable --now fprintd oriole-fingerprint-trusty oriole-fingerprint-storage
```

## Documentation

German notes in the main project:

- [Fingerprint: how it works and what was tested](https://github.com/Rocho-EL-Locho/pixel6-nura-postmarketos-unofficial/blob/main/docs/e/2026-12-17-fingerabdruck.md)
- [Feasibility study](https://github.com/Rocho-EL-Locho/pixel6-nura-postmarketos-unofficial/blob/main/docs/e/2026-12-17-fingerabdruck-machbarkeit.md)

## License

GPL-3.0-or-later, see `LICENSE`, except the C helpers in `tools/` (`fp-bridge.c`, `libfpprop.c`), which are GPL-2.0 as stated
in their SPDX lines (`LICENSE-GPL-2.0`), and `plasma/BottomIconIndicator.qml` (GPL-2.0-or-later, KDE).
