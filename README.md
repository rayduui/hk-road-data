# hk-road-data

Hong Kong road data from the Transport Department, converted every month into small files that a car computer can download and use offline.

**For alerts and display only.** The data can be late, incomplete or wrong, and a GPS position can match the wrong road. Do not use it on its own to control a vehicle. Road signs always take priority.

## Download

The newest release is always at:

```
https://github.com/rayduui/hk-road-data/releases/latest/download/manifest.json
```

Read `manifest.json` first. It lists each file with its size, record count and SHA-256, so a client can skip files it already has and verify the ones it downloads. Stop if `schema_version` is not one you support. If a release appears midway through a download the hashes will not match: start again from the manifest.

| File | Contents |
|---|---|
| `speed_cameras.json` | Speed enforcement camera housings. The source leaves out government tunnels and control areas |
| `red_light_cameras.json` | Junctions with red light cameras |
| `tolls.json` | Toll points and rates of tunnels, including time-varying tolls |
| `bus_lanes.json` | Bus-only lanes with their hours |
| `speed_limits.json.gz` | Road sections with a specified speed limit |
| `roads.json.gz` | Road centrelines with names, level and direction |

Every file is an object with `schema_version`, `attribution` and `records`.

## Fields

Positions are WGS84 degrees, latitude first. Lines are simplified to within 0.5 m. `null` means unknown.

**Roads, speed limits and bus lanes**
- `points`: the line. When `oneway` is true the record applies only to traffic moving in the order of the points; otherwise to both directions.
- `elevation`: relative level where roads overlap. 0 is ground, positive is a flyover, negative is underground.
- `road_id`: the `id` of the matching record in `roads.json.gz`.
- `limit_kph`: **the source has no record for most roads, including those at 50 km/h.** A road missing from this file has an unknown limit. This project does not guess one.
- `hours`, `days`: as written in the source. `days` is Y or N for Monday to Sunday, then public holidays.

**Cameras**
- `bearing`: direction of the traffic being watched, in degrees. `bearing_source` is `road` when measured from the matched road, or `description` when it is only the compass direction written in the source, which can be well off the road's true heading.
- `limit_kph`: specified limit of the matched road at the camera, or `null`.

**Tolls**
- `vehicle`: class code from the source, such as `PC` for private car, `MC` for motorcycle and `TA` for taxi.
- `effective`: date the rate starts. Several dates can be present; use the newest one that has passed.
- `days`, `from`, `to`: only on time-varying rates. `A` is Monday to Saturday except public holidays, `B` is Sundays and public holidays.

## How it runs

`.github/workflows/release.yml` runs on the 15th of each month, or by hand from the Actions tab. It publishes a release only when the data has changed. The build stops, leaving the last release in place, if a source is missing, has shrunk by more than 20%, holds an unexpected speed limit or has positions outside Hong Kong.

GitHub turns off scheduled workflows in public repositories after 60 days without activity. Data updates are committed to `latest/`, which normally prevents that. If GitHub emails you about it, re-enable the workflow in the Actions tab.

To build locally with Python 3.12 or newer and no other packages (downloads about 500 MB):

```sh
python3 -m unittest
python3 -m hkroad.build
```

## Source and terms

Contains data from the Transport Department of the Government of the Hong Kong Special Administrative Region, obtained through [DATA.GOV.HK](https://data.gov.hk/en/). The Government owns the intellectual property rights in the data, which is provided as is, without warranty. Use is subject to the [DATA.GOV.HK terms](https://data.gov.hk/en/terms-and-conditions). This project converts the data and is not endorsed by the Government.

- [Locations of Speed Enforcement Camera housing](https://data.gov.hk/en-data/dataset/hk-td-tis_26-locations-of-sec)
- [Junctions with Red Light Camera System installed](https://data.gov.hk/en-data/dataset/hk-td-tis_25-junctions-with-rlc)
- [Road Network (2nd Generation)](https://data.gov.hk/en-data/dataset/hk-td-tis_15-road-network-v2)
