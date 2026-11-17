# NOAA SWPP development inputs

Authentic raw GHCNh v1.1 reports for UTC points [2025-07-07, 2025-07-14). Development data, not the final three-authority study. No QC/selection/proxy is applied.

Original headers, row bytes, flags and duplicates are retained; parent ordinals/physical spans are in each records manifest. UTC observation points receive no hour-ending shift. Station mappings are evidenced by complete HOMR responses, including the extra KICT radar record.

New acquisitions under ADR-0034; PSV hashes match the approved W2A parents. No claim of reproducing the missing November 16 HOMR responses, as-issued publication times, source accuracy/completeness or authority-wide temperature exposure.

Source: NOAA/NCEI Global Historical Climatology Network - Hourly, version 1.1. Dataset https://www.ncei.noaa.gov/products/global-historical-climatology-network-hourly ; metadata https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01688 . CC0-1.0; retain NOAA attribution and subset access dates below.

From prototype/, after README environment setup: `python manage.py import_noaa_slice`; repeat to verify reuse. Offline reconstruction: `python manage.py build_noaa_slice --inputs-dir <saved-originals> --expected-sources <reviewed-six-source-hashes.json> --output-dir <new-package-directory>`. Changed parent bytes stop exact reconstruction. Normal Django launches do no preparation. Full source preparation remains later work.

Raw report counts: {"KICT": 243, "KOKC": 261, "KOMA": 265}. Expected slots: 168 authority hours, 504 station hours; these are not usable-weather counts.

Actual source identities and acquisitions:

```json
[
  {
    "completed_at_utc": "2026-11-17T16:44:59.815216+00:00",
    "file": "GHCNh_USW00013967_2025.psv",
    "sha256": "f437ed584c11b5492f487696a48838d45335e3948ef76c64f293b8eed416ea3a",
    "source_url": "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year/2025/psv/GHCNh_USW00013967_2025.psv"
  },
  {
    "completed_at_utc": "2026-11-17T16:44:54.789427+00:00",
    "file": "homr-KOKC.json",
    "sha256": "b8799408eff130f342234b326e14614620480c687b97ba100da0a86127bbfdaf",
    "source_url": "https://www.ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:KOKC"
  },
  {
    "completed_at_utc": "2026-11-17T16:45:15.977953+00:00",
    "file": "GHCNh_USW00003928_2025.psv",
    "sha256": "f9f96a8a8fb0416c3dd49ea5321e2a71f82d63f4aea2b5876811f80b7e1a1357",
    "source_url": "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year/2025/psv/GHCNh_USW00003928_2025.psv"
  },
  {
    "completed_at_utc": "2026-11-17T16:44:57.105068+00:00",
    "file": "homr-KICT.json",
    "sha256": "a53073b199f35dab05b0d943227fa58998e84cabec661cfa3245461b0ae297bd",
    "source_url": "https://www.ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:KICT"
  },
  {
    "completed_at_utc": "2026-11-17T16:45:28.520789+00:00",
    "file": "GHCNh_USW00014942_2025.psv",
    "sha256": "36411e0e0fbe01b503ab40133e94ad94c6520d48c2e995921a6a58203b95aef6",
    "source_url": "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year/2025/psv/GHCNh_USW00014942_2025.psv"
  },
  {
    "completed_at_utc": "2026-11-17T16:44:57.253870+00:00",
    "file": "homr-KOMA.json",
    "sha256": "cd731748866dd0410ee342d176240bd6de62c7e1365e49cf137e80385e1abff2",
    "source_url": "https://www.ncei.noaa.gov/access/homr/services/station/search?qid=ICAO:KOMA"
  }
]
```
