# Changelog

## 1.0.0 (2026-12-18)

First release as a separate repository, moved from the private package `finger-google-oriole` r5.
Behaviour is unchanged; sources, comments, log messages and names were translated to English. The only functional
addition is the haptics calibration path (see below). The data directory `/var/lib/oriole-finger` and its layout
(including `finger.json`, `geheim.json`, `mfg_data.img`, `daten/`, `ss/persist` and the JSON keys inside) and all
paths into `persist` are unchanged.

Renames:

- install directory `/usr/lib/oriole/finger` -> `/usr/lib/oriole-fingerprint` (the private Android root is now
  `/usr/lib/oriole-fingerprint/root`, `dummy.pol` is `/usr/lib/oriole-fingerprint/dummy.pol`)
- `oriole-finger` -> `oriole-fingerprint`
- `freigabe.py` -> `unlock.py` (subcommands `einrichten` -> `setup`, `freigabe` -> `token`)
- `haptik.py` -> `haptics.py` (arguments `entsperrt|fremd|schritt` -> `unlock|reject|step`)
- `speicher.py` -> `storage.py` (subcommands `dienst` -> `service`, `rpmb-abzug` -> `rpmb-dump`; options `--daten` ->
  `--data`, `--echt` -> `--real`; the default is still the dry run)
- `fp-umgebung` -> `fp-env` (subcommands `laden` -> `load`, `dienst` -> `service`, internal `innen` -> `inside`,
  `dienst-innen` -> `service-inside`), `fp-speicher` -> `fp-storage`
- `oriole-finger-punkt` -> `oriole-fingerprint-icon`, user unit `oriole-finger-punkt.service` ->
  `oriole-fingerprint-icon.service`
- `oriole-finger-speicher.service` -> `oriole-fingerprint-storage.service`, `oriole-finger-trusty.service` ->
  `oriole-fingerprint-trusty.service`
- `fp-bruecke` -> `fp-bridge` (source `fp-bruecke.c` -> `fp-bridge.c`); **the private root must be rebuilt**
  (`tools/build-env.sh`), the binary is now `vendor/bin/fp-bridge` inside the root. The text protocol between
  `oriole-fingerprint` and `fp-bridge` is now English: commands `sitzung`, `schluessel`, `schluessel-weg`, `anlernen`,
  `pruefen`, `abbrechen`, `auflisten`, `entfernen`, `kennung`, `entsperren`, `unten`, `oben`, `hell`, `ende` ->
  `session`, `challenge`, `revoke-challenge`, `enroll`, `authenticate`, `cancel`, `list`, `remove`, `auth-id`, `unlock`,
  `down`, `up`, `bright`, `end`; events `ereignis ...` -> `event ...` (`schluessel`, `schluessel-weg`, `aufnahme`,
  `fehler`, `angelernt`, `erkannt`, `fremd`, `gesperrt`, `gesperrt-dauerhaft`, `gesperrt-aufgehoben`, `beruehrung`,
  `liste`, `entfernt`, `kennung`, `kennung-ungueltig`, `geschlossen`, `dienst-weg`, `hell` -> `challenge`,
  `challenge-revoked`, `acquired`, `error`, `enrolled`, `authenticated`, `rejected`, `lockout`, `lockout-permanent`,
  `lockout-cleared`, `interaction`, `enumerated`, `removed`, `auth-id`, `auth-id-invalid`, `closed`, `service-died`,
  `bright`); status lines `misslungen`, `hinweis`, `wartet`, `bereit` -> `failed`, `note`, `waiting`, `ready`
- `umgebung-bauen.sh` -> `tools/build-env.sh` (now takes the oriole-gnss root tarball as an argument instead of a path
  inside the main repository; the Android NDK compiler is taken from `NDK_CC`)
- environment: `FP_DATEN` -> `FP_DATA` (value unchanged), `STUFE` -> `LEVEL`, `LESEN` -> `LOG_READS`;
  `FP_LHBM` is unchanged
- temporary file suffix `.neu` -> `.new` (`finger.json.new`, `geheim.json.new`, `mfg_data.img.new`, `/data/props/.new<tid>`)
- the icon's CSS class `drauf` -> `pressed`

Unchanged on purpose: PAM file `kde-fingerprint`, `/etc/systemd/system/fprintd.service`, the QML path, the layer-shell
namespace `oriole-finger`, `StateDirectory=oriole-finger`, `/dev/trusty-ipc-dev0`, `/dev/goodix_fp`, all Trusty port
names, ioctl numbers and timings.

Haptics: the calibration file is now `/var/lib/oriole/haptics.cal`; if it is missing, the old
`/var/lib/oriole/haptik.cal` is read.
