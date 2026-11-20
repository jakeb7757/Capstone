"""Offline build and verification of frozen full-study NOAA inputs (ADR-0056)."""

import csv
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import io
import json
from itertools import zip_longest
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .noaa_psv import (
    CONTRACTS, HEADER_SHA256, LOCATOR, MAX_BYTES, PROJECTED_FIELDS_13, PUBLIC_HEADERS, TOTAL_BYTES,
    NOAAInputError, acquisition as _validate_homr_acquisition, checked, check_identity, compressed, decoded, identity,
    json_bytes, mapping_identity, parse_json, read_file, require,
)


STUDY_DIRECTORY = Path("data/study/noaa-2025")
MANIFEST_NAME = "manifest.json"
SCHEMA_VERSION = "gridforecast-noaa-study-2025-v1"
AUTHORITIES = ("SWPP", "MISO", "ERCO")
WARMUP_START = datetime(2024, 12, 1, tzinfo=UTC)
TARGET_START = datetime(2025, 1, 1, tzinfo=UTC)
TARGET_END = datetime(2026, 1, 1, tzinfo=UTC)
LOCATOR_HEADER = ("extract_record", "parent_record", "physical_start", "physical_end")
STUDY_CONTRACTS = {**CONTRACTS, "payload_projection": "ghcnh-temperature-13-fields-v1"}
_YEAR_RE = re.compile(r"[0-9]+")


@dataclass(frozen=True)
class StudyStation:
    icao: str
    ghcnh_id: str
    authority: str
    role: str
    homr_sha256: str
    homr_byte_size: int
    homr_ncdc_station_id: str
    homr_retrieval_sha256: str

    @property
    def homr_source_name(self):
        return f"homr-{self.icao}.json"

    @property
    def homr_extract_name(self):
        return f"{self.icao}.homr.json.gz"


@dataclass(frozen=True)
class StudyPsvSource:
    icao: str
    ghcnh_id: str
    year: int
    parent_sha256: str
    parent_byte_size: int
    metadata_sha256: str

    @property
    def parent_name(self):
        return f"{self.ghcnh_id}_{self.year}.psv"

    @property
    def extract_name(self):
        return f"{self.icao}_{self.year}.psv.gz"

    @property
    def locator_name(self):
        return f"{self.icao}_{self.year}.locators.csv.gz"

    @property
    def url(self):
        return (
            "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/"
            f"hourly/access/by-year/{self.year}/psv/GHCNh_{self.ghcnh_id}_{self.year}.psv"
        )


STATIONS_13 = (
    StudyStation("KOKC", "USW00013967", "SWPP", "primary",
                 "b8799408eff130f342234b326e14614620480c687b97ba100da0a86127bbfdaf", 58340, "10009317",
                 "e8a6543128c68cb61e636ac805b50ae2957766fe0a705655eb3d592773cfe8be"),
    StudyStation("KICT", "USW00003928", "SWPP", "primary",
                 "a53073b199f35dab05b0d943227fa58998e84cabec661cfa3245461b0ae297bd", 61839, "10004615",
                 "cffffb4876e2996f51f4be8e02738a53ff1db3b5b6f1ac3aad59dca918c4e05e"),
    StudyStation("KOMA", "USW00014942", "SWPP", "primary",
                 "cd731748866dd0410ee342d176240bd6de62c7e1365e49cf137e80385e1abff2", 57959, "20013226",
                 "be9e91ff32e571d76c1c78a79314d5f43025b3753ab1ac1896948c9418e6ffca"),
    StudyStation("KAMA", "USW00023047", "SWPP", "backup",
                 "bbbd4ede85b3c65592438c72800990f31161b3346b518e8f06a731509f8abe62", 62457, "20025849",
                 "6314b18c21b87f107254b3fac484a2fdef1a6752e8fd30df4098eb084706d5a9"),
    StudyStation("KMSP", "USW00014922", "MISO", "primary",
                 "e7e6e3390fba4c60bd35024847bcb737973b77483960a270dd56d36186434d9c", 62647, "20010769",
                 "0c632f1afe45573d1afdd81c3d11c11c7204efc639ff4a149c0c9db17fe68b86"),
    StudyStation("KDTW", "USW00094847", "MISO", "primary",
                 "72639ddbe2ae0d628cffb92284f486c5e0c20684606b2b9096307b5ccd336f2f", 58527, "20009972",
                 "2a65305a75a439836d6c737e58f4376270d5db74318fb05593c210ac8397c282"),
    StudyStation("KMSY", "USW00012916", "MISO", "primary",
                 "3abe9055c8b552be644f06e18a25768d1a48c678125e2edb65f2c032812f2a73", 59295, "20008704",
                 "ebe58a1fc8618daec30bfc349d9c12f2d1201835838866017a6d9977ec38605a"),
    StudyStation("KIND", "USW00093819", "MISO", "backup",
                 "4245f56c57f45d53f82ff1e45e3a76cbf1e453d38dcd5e6ee6889beaa7e594e8", 63907, "20006268",
                 "da628b52c167f5c7999e7b3ff5d51709fbf0c638f58838a57a39288b6c5eb563"),
    StudyStation("KDFW", "USW00003927", "ERCO", "primary",
                 "94b91ef42f5d147649a2235118f20fff338cbd0a6b516afd78bc54474210a1a4", 57857, "20025974",
                 "69762ead01eeefb580c5897b63276571af06842a0a448bde8604b8852f99de90"),
    StudyStation("KIAH", "USW00012960", "ERCO", "primary",
                 "bc073e7f0d67f005cf4e30f6eb59d5031a7eb0713867f0b17e81f602fd781a64", 57271, "20024558",
                 "2188872b80b76b2d5343b1cdaba14e4e3dda3fcf8720023750902366d48ea55d"),
    StudyStation("KSAT", "USW00012921", "ERCO", "primary",
                 "3148d4579ad3482d79b021682c68cbfe69a662e0e3aed7b7489e44a41d5218bf", 58394, "20024426",
                 "65c2095d2c377d70de20edb5b9c3f497b16e028e82904897c6cb0126aa0bac45"),
    StudyStation("KMAF", "USW00023023", "ERCO", "primary",
                 "54c6d985dd1b5cccb32cd5a18ec4ed88d23b41fe167995f554aa3fea5d92191d", 61156, "20025211",
                 "f16fddb2bb65dbc2d54d59ce59c39fb2890a88f3aa69288d4640027d96c7f54e"),
    StudyStation("KAUS", "USW00013904", "ERCO", "backup",
                 "6f4e4604a3289cf881c0ae531ae91cb9535ecd0de546a825c66ade04f077b9ba", 64211, "20024650",
                 "d166a0f7a2dbdc27eb4a74e4a64d1ac2608235ed5f515394a9ea592d64246c06"),
)

PSV_SOURCES_26 = (
    StudyPsvSource("KOKC", "USW00013967", 2024, "a745521c32d83453941d5da3b3eeed1b72f1c5b4aa4cd5dff6517fae4d07a496", 12415421,
                   "58d10cc7705213841f2c72c10d060977361d70cfd6d4be7656c41d44115a0b35"),
    StudyPsvSource("KOKC", "USW00013967", 2025, "f437ed584c11b5492f487696a48838d45335e3948ef76c64f293b8eed416ea3a", 11813454,
                   "f7ea9020a2ddb54854829be311c985169293bffcdae5f7e1c112fb5be1509918"),
    StudyPsvSource("KICT", "USW00003928", 2024, "fee620c6d9dde744798e56288fdaf2cf31a006d21394f2ccc29b6a32ca775cc4", 12054804,
                   "88fb0270cda3c048870674d479e42d2253e23f89b46045c9d68524c014d261f8"),
    StudyPsvSource("KICT", "USW00003928", 2025, "f9f96a8a8fb0416c3dd49ea5321e2a71f82d63f4aea2b5876811f80b7e1a1357", 11582511,
                   "db998a182179c01f9a07f2c60758fac3b2c0b5c4ad041c4f0f9e988b01343bd5"),
    StudyPsvSource("KOMA", "USW00014942", 2024, "adde1cdd21ed2b4f2a85cad78940f63209a0b31168c8631c8908e71847b037c4", 12223489,
                   "8c65d8e03789f67d5f1e8c3e18e894f81fbb41cb22ef21c241a0ec0decfcdf5d"),
    StudyPsvSource("KOMA", "USW00014942", 2025, "36411e0e0fbe01b503ab40133e94ad94c6520d48c2e995921a6a58203b95aef6", 11635802,
                   "a58526d7ea9346f11c40b1d50408cda8b30a2a53d0344d066f05dc69be3d294b"),
    StudyPsvSource("KAMA", "USW00023047", 2024, "48134b9cd56bfca6a20e8b0fe296b4e1afd47d48ff1f07e3a952de0fbc0c140c", 11659455,
                   "91d27157d19064836c5244438c6650a80e04d8a6b47fff4e43682a826f740c4a"),
    StudyPsvSource("KAMA", "USW00023047", 2025, "e7269e623b404b80619a0de592abd5a2af9aa08bdd6de143520de5d0fdf9a4b0", 11627753,
                   "b5784bef88fdcc84a21af073eddfe213636a55bb2a8cd0fee4afe394d9900b9e"),
    StudyPsvSource("KMSP", "USW00014922", 2024, "2098d9cc728d395c38b0e99ad955702c64a7e17c7f00f07411ef5611e5e0e22e", 13058222,
                   "8373ffb0f51fa00ae558cb2c74d3a58a15b2d2b6f54bf4d0ec61825e825830f0"),
    StudyPsvSource("KMSP", "USW00014922", 2025, "24ed51815293d407dbe6c080c194ab10fdfdcb7ad632e8276c02ebdfa46ba8fc", 11964084,
                   "16e1a4c9b81ee342803236f95bf4ac366579fd16730efa6dc1029eba344f656f"),
    StudyPsvSource("KDTW", "USW00094847", 2024, "00aabb98141d58024a9c2a4fd35d3d38187712fa9a0aa3aa02059679500557ed", 13642151,
                   "5f96f142882ff3e1edda5f427371588fa6d864347ab809ee045255bf8df9a2f9"),
    StudyPsvSource("KDTW", "USW00094847", 2025, "fedceb3a6d9afdb9c457a456182c9e81823f665b54d7780518b02da987c059e8", 12926013,
                   "6d35dbcf53373466da3bc8d5fc401cb2a7bf1fa2a2047689baa8988afb2cebff"),
    StudyPsvSource("KMSY", "USW00012916", 2024, "6a9539ed990fcca8a1d6cec88d355bd33078d0b02150fd760e931b33d6ab65ad", 13369402,
                   "358b69cd203b3df7e6bf26651ce9594f1dcc216050778f8d5bad219e0c498fa3"),
    StudyPsvSource("KMSY", "USW00012916", 2025, "b79c010b01267d1692c71a97ad5a6612eeef7437926b91109a588b1ac1272b13", 11911731,
                   "c91e94d7a1df113d9a3179b6f9c7fedd4df49dec6fa85f7c582cd425dece1ec5"),
    StudyPsvSource("KIND", "USW00093819", 2024, "3e8575b43bc49c57569f369dfa0e905ec63b1fe0bd28c255e9d62f8b14e948d4", 13009621,
                   "1fbdd68a11feb04a34136a1fecb40a10dd0bbaed02abeab3be97f06176e10cdb"),
    StudyPsvSource("KIND", "USW00093819", 2025, "b99da517931174d2c18051cb26f5d3e17e6ecd0be59591997c701ceaef1fb145", 12047685,
                   "1180f4033284b9a8260b1a86537e416c6ef9605ed42c3ade350b3022b1458e78"),
    StudyPsvSource("KDFW", "USW00003927", 2024, "7905ecca7fe71165c95416da232d7555f9a6c0ddeca7ffd729efc146e7e503be", 12258321,
                   "f6091ed88cf03847e61af65b454dd1ce3bb8e5de40f7dd9563b36ec4edee2520"),
    StudyPsvSource("KDFW", "USW00003927", 2025, "ce8636f8a0f2a59a1d0e60f3033e0f5f535b3dcba66d83bbba6eea4957e667c7", 11394794,
                   "2a17661436897003910519b9480157c5867928be74426679d1363c18c0b4eb23"),
    StudyPsvSource("KIAH", "USW00012960", 2024, "6063f5ae7fb401ebf11c4ad5875be6735b61cbb183d1acade1a1dd634178ccbc", 12565818,
                   "f5138c0a6b57f73539fafe94e7c91bbb848db7420c9d66e8b00c69f2193df909"),
    StudyPsvSource("KIAH", "USW00012960", 2025, "f4f890a1619928eb3575a258e5415d934907e84afb774f9407da826410fa7d0b", 11508585,
                   "6c4248af94ede32eb658394a7c6a10404f3c5a4006ece400219a1ed0788efeae"),
    StudyPsvSource("KSAT", "USW00012921", 2024, "ad7f77692a21786dc7df438fc8e5e2715b03a52fb75b47a7e49efba2fcd72891", 12714155,
                   "1dd19503c1159d9e6937e6dfc0958bb79c879daa63efc8a968715ccac7d8c852"),
    StudyPsvSource("KSAT", "USW00012921", 2025, "f8dfc71c545dfc24adbe81bebf5a96ba16764e7e252a908a21c8adc572255b06", 11690529,
                   "bdb5c7563ee59aa5607d235b2def485915984e04ba916b608513b3c567c81d97"),
    StudyPsvSource("KMAF", "USW00023023", 2024, "9c0010d9d51e158d10570319d80f0ba27164b221d39744fff9e2d8e30ab4b19f", 10831066,
                   "359dab4141060ffcea3030a84e78d48e9ef656b90cb77bb0a9f411ddadade93a"),
    StudyPsvSource("KMAF", "USW00023023", 2025, "378ba34a4db7fa5c92bb6e3ca44708f226349be573bd3ba36e62ae4e0200fbc9", 10228943,
                   "8075861c94cd32d3c8771fd203d17ba833e8553c59f856245b3879ea056550ef"),
    StudyPsvSource("KAUS", "USW00013904", 2024, "b72866b76ad473a0c8ddcdc4ffb85e11d102906b2a0c434e71187779cf3e8381", 10314780,
                   "8db3b0b811bcdddeb3aeac40d156a53ecf05eb6406cb39287abd19399d3e7c57"),
    StudyPsvSource("KAUS", "USW00013904", 2025, "7bee3481f9b642e1e7b9228c71b957395d101260eaef1f188080b633303f636e", 9491078,
                   "af0cb23f3cdf95923a8e3dc4977d7cfa2b461dbaac9da55630b215f6ae7adaa2"),
)


@dataclass(frozen=True)
class StudyWeatherRow:
    locator: str
    instant: datetime
    payload: dict
    original_locator: dict


@dataclass(frozen=True)
class StudyWeatherSource:
    station: StudyStation
    source: StudyPsvSource
    entry: dict
    homr_entry: dict
    rows: list[StudyWeatherRow]


def _scope():
    return {
        "authorities": list(AUTHORITIES),
        "stations": {s.icao: s.ghcnh_id for s in STATIONS_13},
        "target": [TARGET_START.isoformat(), TARGET_END.isoformat()],
        "warmup": [WARMUP_START.isoformat(), TARGET_START.isoformat()],
        "years": [2024, 2025],
    }


def _year_bounds(year):
    return (WARMUP_START, TARGET_START) if year == 2024 else (TARGET_START, TARGET_END)


def _psv_acquisition(source, metadata_bytes):
    metadata = parse_json(metadata_bytes)
    require(isinstance(metadata, dict) and isinstance(metadata.get("headers"), dict),
            "acquisition_invalid", "Saved PSV acquisition metadata must include headers.", source.parent_name)
    allowed_headers = PUBLIC_HEADERS | {"Retry-After"}
    raw_headers = metadata["headers"]
    require(set(raw_headers) <= allowed_headers
            and all(isinstance(raw_headers[k], str) for k in raw_headers if k != "Retry-After")
            and (raw_headers.get("Retry-After") is None or isinstance(raw_headers.get("Retry-After"), str)),
            "acquisition_invalid", "Unexpected headers in saved PSV acquisition metadata.", source.parent_name)
    acquisition = {
        "source_url": metadata.get("url"),
        "retrieved_at_utc": metadata.get("retrieved_at_utc"),
        "http_status": metadata.get("http_status"),
        "http_headers": {k: v for k, v in raw_headers.items() if k in PUBLIC_HEADERS and v is not None},
        "parent_sha256": metadata.get("sha256"),
        "parent_byte_size": metadata.get("bytes"),
        "saved_metadata_sha256": identity(metadata_bytes)["sha256"],
    }
    _validate_psv_acquisition(acquisition, source)
    return acquisition


def _validate_psv_acquisition(acquisition, source):
    expected_keys = ("source_url", "retrieved_at_utc", "http_status", "http_headers",
                     "parent_sha256", "parent_byte_size", "saved_metadata_sha256")
    require(isinstance(acquisition, dict) and set(acquisition) == set(expected_keys),
            "acquisition_invalid", "PSV acquisition metadata does not match required schema.", source.parent_name)
    require(acquisition["source_url"] == source.url
            and type(acquisition["http_status"]) is int and acquisition["http_status"] == 200
            and acquisition["parent_sha256"] == source.parent_sha256
            and acquisition["parent_byte_size"] == source.parent_byte_size
            and acquisition["saved_metadata_sha256"] == source.metadata_sha256,
            "acquisition_invalid", "PSV acquisition evidence disagrees with frozen identity.", source.parent_name)
    try:
        instant = datetime.fromisoformat(acquisition["retrieved_at_utc"])
    except (TypeError, ValueError) as error:
        raise NOAAInputError("acquisition_invalid", "Saved PSV retrieval time is invalid.", source.parent_name) from error
    headers = acquisition["http_headers"]
    require(instant.utcoffset() == timedelta(0) and isinstance(headers, dict)
            and set(headers) <= PUBLIC_HEADERS and all(isinstance(v, str) for v in headers.values()),
            "acquisition_invalid", "Expected public aware UTC PSV acquisition headers.", source.parent_name)
    if "Content-Length" in headers:
        try:
            require(int(headers["Content-Length"]) == source.parent_byte_size,
                    "acquisition_invalid", "Content length disagrees with PSV size.", source.parent_name)
        except ValueError as error:
            raise NOAAInputError("acquisition_invalid", "Invalid PSV Content-Length.", source.parent_name) from error


def _find_homr(homr_dirs, station):
    matches = []
    for directory in homr_dirs:
        base = Path(directory)
        data_path = base / station.homr_source_name
        meta_path = base / f"{station.homr_source_name}.retrieval.json"
        if data_path.exists() or meta_path.exists():
            require(data_path.is_file() and meta_path.is_file(),
                    "input_unavailable", "Incomplete HOMR pair in source directory.", station.homr_source_name)
            matches.append((read_file(base, station.homr_source_name),
                            read_file(base, f"{station.homr_source_name}.retrieval.json")))
    require(len(matches) >= 1, "input_unavailable", "Missing saved HOMR response.", station.homr_source_name)
    raw, meta_bytes = matches[0]
    for other_raw, other_meta in matches[1:]:
        require(other_raw == raw and other_meta == meta_bytes,
                "output_conflict", "Conflicting duplicate HOMR responses across directories.", station.homr_source_name)
    return raw, meta_bytes


def _iter_study_psv(data, ghcnh_id, expected_year, *, collect_payload=False):
    spans = []

    def lines():
        for number, line in enumerate(io.BytesIO(data), 1):
            spans.append(line)
            yield line.decode("utf-8-sig" if number == 1 else "utf-8")

    reader = csv.reader(lines(), delimiter="|", strict=True)
    previous = 0
    header = None
    idx = None
    try:
        for ordinal, fields in enumerate(reader, 1):
            raw = b"".join(spans)
            spans.clear()
            first, last = previous + 1, reader.line_num
            previous = last
            locator = f"{LOCATOR}:{ghcnh_id}:{expected_year}:parent-record:{ordinal}"
            if ordinal == 1:
                fingerprint = hashlib.sha256(
                    b"gridforecast-ghcnh-header-v1\n"
                    + json.dumps(fields, separators=(",", ":"), ensure_ascii=True).encode("ascii")
                ).hexdigest()
                require(len(fields) == 329 and len(set(fields)) == 329 and all(fields)
                        and fingerprint == HEADER_SHA256,
                        "psv_header", "Unsupported ordered NOAA study header.", locator)
                header = fields
                col = {name: fields.index(name) for name in PROJECTED_FIELDS_13}
                idx = tuple(col[name] for name in PROJECTED_FIELDS_13)
                yield {"header_raw": raw, "last_line": last}
            else:
                require(len(fields) == 329, "psv_width", "Blank/malformed NOAA PSV row width.", locator)
                vals = tuple(fields[pos] for pos in idx)
                require(vals[0] == ghcnh_id, "station_invalid", "Station differs from declared source.", locator)
                date_tokens = vals[2:7]
                require(all(_YEAR_RE.fullmatch(tok) for tok in date_tokens),
                        "timestamp_invalid", "UTC components require ASCII decimal digits.", locator)
                try:
                    instant = datetime(*(int(tok) for tok in date_tokens), tzinfo=UTC)
                except (ValueError, OverflowError) as error:
                    raise NOAAInputError("timestamp_invalid", "Invalid UTC observation instant.", locator) from error
                expected_date = f"{instant:%Y-%m-%dT%H:%M:%S}"
                require(instant.year == expected_year and vals[1] == expected_date,
                        "timestamp_invalid", "DATE and components must agree as source UTC minutes.", locator)
                yield {
                    "ordinal": ordinal,
                    "first": first,
                    "last": last,
                    "instant": instant,
                    "raw": raw,
                    "payload": dict(zip(PROJECTED_FIELDS_13, vals, strict=True)) if collect_payload else None,
                }
        require(header is not None, "psv_header", "The NOAA PSV source is empty.")
    except (csv.Error, UnicodeError) as error:
        raise NOAAInputError("psv_invalid", "Malformed or non-UTF-8 NOAA PSV source.") from error


def _publish(staged, destination):
    if not destination.exists():
        try:
            staged.rename(destination)
            return
        except OSError:
            if not destination.exists():
                raise
    require(destination.is_dir(), "output_conflict", "Output path is not a directory.", destination.name)
    staged_names = {p.name for p in staged.iterdir()}
    existing_names = {p.name for p in destination.iterdir()}
    require(existing_names <= staged_names, "output_conflict", "Existing package has undeclared files.")
    for file in staged.iterdir():
        target = destination / file.name
        if target.exists():
            require(read_file(destination, file.name) == file.read_bytes(),
                    "output_conflict", "Existing package file differs.", file.name)
    for file in staged.iterdir():
        target = destination / file.name
        if not target.exists():
            with target.open("xb") as out:
                out.write(file.read_bytes())


def _readme_bytes(counts, manifest_sha256, package_bytes):
    rows_lines = "\n".join(
        f"| {s.icao} | `{s.ghcnh_id}` | {s.authority} | {s.role} | {s.homr_ncdc_station_id} | "
        f"{counts[(s.icao, 2024)]:,} | {counts[(s.icao, 2025)]:,} |"
        for s in STATIONS_13
    )
    total_2024 = sum(counts[(s.icao, 2024)] for s in STATIONS_13)
    total_2025 = sum(counts[(s.icao, 2025)] for s in STATIONS_13)
    return (
        "# Frozen NOAA GHCNh v1.1 weather sources (Dec 2024 warm-up and 2025)\n\n"
        "This package preserves raw extracted observations from the official NOAA/NCEI Global Historical "
        "Climatology Network - Hourly (GHCNh v1.1) archives and HOMR station-identity responses across all 13 "
        "approved ADR-0008 stations (10 primaries across SWPP, MISO, ERCO plus 3 backup sensitivity stations).\n\n"
        "- Dataset: https://www.ncei.noaa.gov/products/global-historical-climatology-network-hourly\n"
        "- Metadata: https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C01688\n"
        "- License / Reuse: CC0-1.0 (retain NOAA attribution and actual acquisition dates in "
        "[manifest.json](manifest.json)).\n"
        "- Study scope: December 2024 warm-up `[2024-12-01T00:00Z, 2025-01-01T00:00Z)` and 2025 target "
        "`[2025-01-01T00:00Z, 2026-01-01T00:00Z)`.\n\n"
        "## Station row counts (raw reports, before QC/selection)\n\n"
        "| ICAO | GHCNh ID | Authority | Role | NCDC Station ID | Dec 2024 Rows | 2025 Rows |\n"
        "|---|---|---|---|---|---:|---:|\n"
        f"{rows_lines}\n"
        f"| **Total** | **13 stations** | **3 BAs** | **10 primary + 3 backup** | — | "
        f"**{total_2024:,}** | **{total_2025:,}** |\n\n"
        f"- Manifest SHA-256: `{manifest_sha256}`\n"
        f"- Verified stored extract/HOMR/locator/manifest bytes: `{package_bytes:,}`\n"
        "- Clock & unit contract: UTC observation minutes (`DATE` matches ASCII `Year..Minute`); "
        "exact original temperatures preserved in `.psv.gz` without unit conversion or interpolation. "
        "Offline checks: `python manage.py verify_noaa_study` ([ADR-0056](../../../docs/decisions/pr-phase2-noaa-study-package-import/0056-full-study-noaa-package-selection-and-proxies.md)).\n"
    ).encode("utf-8")


def build_noaa_study(psv_dir, homr_dirs, output_dir):
    """Build and verify the frozen 13-station full-study NOAA package from saved originals."""
    psv_root = Path(psv_dir)
    homr_roots = tuple(Path(d) for d in homr_dirs) if not isinstance(homr_dirs, (str, Path)) else (Path(homr_dirs),)
    require(bool(homr_roots), "input_unavailable", "Provide at least one HOMR source directory.")
    destination = Path(output_dir)
    destination.parent.mkdir(parents=True, exist_ok=True)

    by_station = {s.icao: s for s in STATIONS_13}
    homr_entries = {}
    homr_blobs = {}
    for station in STATIONS_13:
        raw_homr, raw_ret = _find_homr(homr_roots, station)
        expected_homr = {"sha256": station.homr_sha256, "byte_size": station.homr_byte_size}
        checked(raw_homr, expected_homr)
        require(identity(raw_ret)["sha256"] == station.homr_retrieval_sha256,
                "acquisition_invalid", "HOMR retrieval sidecar differs from frozen identity.", station.homr_source_name)
        ret = parse_json(raw_ret)
        _validate_homr_acquisition(ret, expected_homr, station.icao, station.ghcnh_id, "mapping")
        ncdc = mapping_identity(raw_homr, station.icao, station.ghcnh_id)
        require(ncdc == station.homr_ncdc_station_id,
                "mapping_invalid", "HOMR ncdcStnId disagrees with frozen station record.", station.homr_source_name)
        packed_homr = compressed(raw_homr)
        homr_blobs[station.homr_extract_name] = packed_homr
        homr_entries[station.icao] = {
            "authority": station.authority,
            "role": station.role,
            "ghcnh_id": station.ghcnh_id,
            "ncdc_station_id": ncdc,
            "original": expected_homr,
            "stored": identity(packed_homr),
            "acquisition": ret,
            "acquisition_sha256": identity(raw_ret)["sha256"],
        }

    try:
        with TemporaryDirectory(dir=destination.parent) as temporary:
            staged = Path(temporary) / "package"
            staged.mkdir()
            for name, blob in homr_blobs.items():
                (staged / name).write_bytes(blob)

            psv_entries = {}
            counts = {}
            total_package_bytes = sum(len(blob) for blob in homr_blobs.values())
            for src in PSV_SOURCES_26:
                raw_psv = read_file(psv_root, src.parent_name)
                checked(raw_psv, {"sha256": src.parent_sha256, "byte_size": src.parent_byte_size})
                raw_meta = read_file(psv_root, f"{src.parent_name}.metadata.json")
                psv_acq = _psv_acquisition(src, raw_meta)

                rows_iter = _iter_study_psv(raw_psv, src.ghcnh_id, src.year)
                header_info = next(rows_iter)
                start, end = _year_bounds(src.year)
                parts = [header_info["header_raw"]]
                loc_buf = io.StringIO(newline="")
                loc_writer = csv.writer(loc_buf, lineterminator="\n")
                loc_writer.writerow(LOCATOR_HEADER)
                kept = 0
                for row in rows_iter:
                    if start <= row["instant"] < end:
                        kept += 1
                        parts.append(row["raw"])
                        loc_writer.writerow((kept + 1, row["ordinal"], row["first"], row["last"]))

                extract_raw = b"".join(parts)
                extract_gz = compressed(extract_raw)
                locators_raw = loc_buf.getvalue().encode("ascii")
                locators_gz = compressed(locators_raw)
                total_package_bytes += len(extract_gz) + len(locators_gz)
                require(total_package_bytes <= TOTAL_BYTES, "size_limit", "NOAA study package exceeds size limit.")

                (staged / src.extract_name).write_bytes(extract_gz)
                (staged / src.locator_name).write_bytes(locators_gz)
                counts[(src.icao, src.year)] = kept
                psv_entries[src.parent_name] = {
                    "icao": src.icao,
                    "station": src.ghcnh_id,
                    "year": src.year,
                    "rows": kept,
                    "header_sha256": HEADER_SHA256,
                    "header": identity(header_info["header_raw"]),
                    "parent": {"sha256": src.parent_sha256, "byte_size": src.parent_byte_size},
                    "acquisition": psv_acq,
                    "artifacts": {
                        src.extract_name: {"stored": identity(extract_gz), "decoded": identity(extract_raw)},
                        src.locator_name: {"stored": identity(locators_gz), "decoded": identity(locators_raw)},
                    },
                }

            manifest = {
                "schema_version": SCHEMA_VERSION,
                "scope": _scope(),
                "contracts": STUDY_CONTRACTS,
                "stations": homr_entries,
                "psvs": psv_entries,
            }
            manifest_raw = json_bytes(manifest)
            (staged / MANIFEST_NAME).write_bytes(manifest_raw)
            (staged / ".gitattributes").write_bytes(
                b"# Preserve frozen compressed NOAA study extracts and manifest bytes (ADR-0056).\n"
                b"/*.gz -text\n"
                b"/manifest.json -text\n"
            )
            package_bytes = total_package_bytes + len(manifest_raw)
            (staged / "README.md").write_bytes(_readme_bytes(counts, identity(manifest_raw)["sha256"], package_bytes))
            summary = verify_noaa_study(staged)
            _publish(staged, destination)
            return summary
    except OSError as error:
        raise NOAAInputError("build_io", "Study NOAA sources could not be read or published.") from error


def _expected_package_files():
    names = {MANIFEST_NAME, "README.md", ".gitattributes"}
    for station in STATIONS_13:
        names.add(station.homr_extract_name)
    for src in PSV_SOURCES_26:
        names.add(src.extract_name)
        names.add(src.locator_name)
    return names


def verify_noaa_study(directory):
    """Verify hashes, schemas, mappings, locators, and counts of the frozen NOAA package."""
    return _read_or_verify_study(directory, parse_rows=False)[0]


def read_noaa_study(directory):
    """Verify the entire frozen NOAA package and return projected 13-field rows with raw_sha256."""
    return _read_or_verify_study(directory, parse_rows=True)


def _read_or_verify_study(directory, *, parse_rows):
    root = Path(directory)
    expected_files = _expected_package_files()
    require(root.is_dir(), "input_unavailable", "NOAA study package directory does not exist.")
    actual_entries = list(root.iterdir())
    require(all(not entry.is_symlink() and entry.is_file() for entry in actual_entries),
            "file_membership", "NOAA study package must contain regular files only.")
    require({entry.name for entry in actual_entries} == expected_files,
            "file_membership", "NOAA study package file membership disagrees with expected 68 files.")

    manifest_raw = read_file(root, MANIFEST_NAME)
    manifest = parse_json(manifest_raw)
    require(isinstance(manifest, dict) and set(manifest) == {"schema_version", "scope", "contracts", "stations", "psvs"},
            "schema_invalid", "NOAA study manifest top-level schema mismatch.")
    require(manifest["schema_version"] == SCHEMA_VERSION and manifest["scope"] == _scope()
            and manifest["contracts"] == STUDY_CONTRACTS,
            "schema_invalid", "NOAA study manifest schema, scope, or contracts differ.")
    require(isinstance(manifest["stations"], dict) and set(manifest["stations"]) == {s.icao for s in STATIONS_13}
            and isinstance(manifest["psvs"], dict) and set(manifest["psvs"]) == {src.parent_name for src in PSV_SOURCES_26},
            "schema_invalid", "NOAA study manifest station or PSV inventory mismatch.")

    total_stored = len(manifest_raw)
    station_data = {}
    for station in STATIONS_13:
        entry = manifest["stations"][station.icao]
        require(isinstance(entry, dict) and set(entry) == {
            "authority", "role", "ghcnh_id", "ncdc_station_id", "original", "stored", "acquisition", "acquisition_sha256"
        }, "schema_invalid", "Station HOMR manifest fields mismatch.", station.icao)
        require(entry["authority"] == station.authority and entry["role"] == station.role
                and entry["ghcnh_id"] == station.ghcnh_id
                and entry["ncdc_station_id"] == station.homr_ncdc_station_id
                and entry["original"] == {"sha256": station.homr_sha256, "byte_size": station.homr_byte_size}
                and entry["acquisition_sha256"] == station.homr_retrieval_sha256,
                "hash_mismatch", "Station HOMR identity disagrees with frozen record.", station.icao)
        stored_homr = read_file(root, station.homr_extract_name)
        checked(stored_homr, entry["stored"])
        total_stored += len(stored_homr)
        require(total_stored <= TOTAL_BYTES, "size_limit", "Package exceeds compressed size limit.")
        raw_homr = decoded(stored_homr, entry["original"])
        _validate_homr_acquisition(entry["acquisition"], entry["original"], station.icao, station.ghcnh_id, "mapping")
        require(mapping_identity(raw_homr, station.icao, station.ghcnh_id) == station.homr_ncdc_station_id,
                "mapping_invalid", "Decoded HOMR mapping disagrees with manifest.", station.homr_extract_name)
        station_data[station.icao] = entry

    by_period = {"warmup": {}, "target": {}}
    by_station = {s.icao: {"warmup": 0, "target": 0, "total": 0} for s in STATIONS_13}
    sources_out = []
    stations_by_icao = {s.icao: s for s in STATIONS_13}

    for src in PSV_SOURCES_26:
        entry = manifest["psvs"][src.parent_name]
        require(isinstance(entry, dict) and set(entry) == {
            "icao", "station", "year", "rows", "header_sha256", "header", "parent", "acquisition", "artifacts"
        }, "schema_invalid", "PSV entry fields mismatch.", src.parent_name)
        require(entry["icao"] == src.icao and entry["station"] == src.ghcnh_id and entry["year"] == src.year
                and entry["header_sha256"] == HEADER_SHA256
                and entry["parent"] == {"sha256": src.parent_sha256, "byte_size": src.parent_byte_size}
                and type(entry["rows"]) is int and entry["rows"] >= 0,
                "schema_invalid", "PSV entry metadata disagrees with frozen identity.", src.parent_name)
        _validate_psv_acquisition(entry["acquisition"], src)
        artifacts = entry["artifacts"]
        require(isinstance(artifacts, dict) and set(artifacts) == {src.extract_name, src.locator_name},
                "schema_invalid", "PSV artifact keys mismatch.", src.parent_name)

        extract_meta = artifacts[src.extract_name]
        locator_meta = artifacts[src.locator_name]
        for meta in (extract_meta, locator_meta):
            require(isinstance(meta, dict) and set(meta) == {"stored", "decoded"},
                    "schema_invalid", "Artifact identity requires stored and decoded hashes.", src.parent_name)
            check_identity(meta["stored"])
            check_identity(meta["decoded"])

        stored_extract = read_file(root, src.extract_name)
        stored_locators = read_file(root, src.locator_name)
        checked(stored_extract, extract_meta["stored"])
        checked(stored_locators, locator_meta["stored"])
        total_stored += len(stored_extract) + len(stored_locators)
        require(total_stored <= TOTAL_BYTES, "size_limit", "Package exceeds compressed size limit.")

        raw_extract = decoded(stored_extract, extract_meta["decoded"])
        raw_locators = decoded(stored_locators, locator_meta["decoded"])
        rows_iter = _iter_study_psv(raw_extract, src.ghcnh_id, src.year, collect_payload=parse_rows)
        header_info = next(rows_iter)
        checked(header_info["header_raw"], entry["header"])

        loc_reader = csv.reader(io.StringIO(raw_locators.decode("ascii"), newline=""), strict=True)
        loc_header = next(loc_reader, None)
        require(loc_header is not None and tuple(loc_header) == LOCATOR_HEADER,
                "record_mapping", "NOAA locator table header is invalid.", src.locator_name)

        start, end = _year_bounds(src.year)
        prev_parent_record = 1
        prev_parent_line = header_info["last_line"]
        collected = [] if parse_rows else None
        count = 0

        for row, loc_fields in zip_longest(rows_iter, loc_reader):
            require(row is not None and loc_fields is not None,
                    "record_mapping", "Extract row count and locator table row count differ.", src.parent_name)
            require(len(loc_fields) == 4, "record_mapping", "Locator row requires 4 columns.", src.locator_name)
            try:
                ext_ord, par_ord, par_start, par_end = (int(tok) for tok in loc_fields)
            except ValueError as error:
                raise NOAAInputError("record_mapping", "Locator row requires integers.", src.locator_name) from error
            require(ext_ord == row["ordinal"] and par_ord > prev_parent_record and par_start > prev_parent_line
                    and par_start - prev_parent_line >= par_ord - prev_parent_record
                    and par_end >= par_start and par_end - par_start == row["last"] - row["first"],
                    "record_mapping", "NOAA parent/extract line span is incoherent.", src.locator_name)
            require(start <= row["instant"] < end,
                    "scope_invalid", "NOAA extract row falls outside declared window.", src.extract_name)
            prev_parent_record, prev_parent_line = par_ord, par_end
            count += 1
            if parse_rows:
                row_hash = identity(row["raw"])["sha256"]
                collected.append(StudyWeatherRow(
                    locator=f"{LOCATOR}:{src.ghcnh_id}:{src.year}:parent-record:{par_ord}",
                    instant=row["instant"],
                    payload=row["payload"],
                    original_locator={
                        "parent_sha256": src.parent_sha256,
                        "parent_record": str(par_ord),
                        "physical_start": str(par_start),
                        "physical_end": str(par_end),
                        "extract_record": str(ext_ord),
                        "raw_sha256": row_hash,
                    },
                ))

        require(count == entry["rows"], "hash_mismatch", "Extract row count differs from manifest.", src.parent_name)
        period = "warmup" if src.year == 2024 else "target"
        by_period[period][src.icao] = count
        by_station[src.icao][period] = count
        by_station[src.icao]["total"] += count
        if parse_rows:
            sources_out.append(StudyWeatherSource(
                station=stations_by_icao[src.icao],
                source=src,
                entry=entry,
                homr_entry=station_data[src.icao],
                rows=collected,
            ))

    summary = {
        "schema_version": SCHEMA_VERSION,
        "manifest_sha256": identity(manifest_raw)["sha256"],
        "package_bytes": total_stored,
        "station_count": len(STATIONS_13),
        "psv_count": len(PSV_SOURCES_26),
        "total_rows": sum(by_station[s.icao]["total"] for s in STATIONS_13),
        "warmup_rows": sum(by_period["warmup"].values()),
        "target_rows": sum(by_period["target"].values()),
        "by_period": by_period,
        "by_station": by_station,
    }
    return summary, sources_out
