---
title: OpenSpool Format Design
---

# OpenSpool Format Design

U1-specific extensions to the [OpenSpool](https://openspool.io/rfid.html) NDEF JSON
format for filament tags, written as an NDEF record with MIME type `application/json`
to NTAG215/216 tags.

## Payload Examples

```json
{
  "protocol": "openspool",
  "version": "1.0",
  "brand": "Generic",
  "type": "PLA",
  "color_hex": "#FF0000",
  "min_temp": 190,
  "max_temp": 220,
  "bed_min_temp": 50,
  "bed_max_temp": 60
}
```

Using the non-standard OpenSpool `subtype` field it is possible to specify a material subtype:

```json
{
  "protocol": "openspool",
  "version": "1.0",
  "type": "PETG",
  "subtype": "Rapid",
  "color_hex": "AFAFAF",
  "additional_color_hexes": ["EEFFEE","FF00FF"],
  "alpha": "FF",
  "brand": "Elegoo",
  "min_temp": "230",
  "max_temp": "260"
}
```

## Field Reference

**Required Fields:**
- `protocol` - Must be "openspool"
- `version` - Specification version (e.g., "1.0")
- `type` - Material type (PLA, PETG, ABS, TPU, etc.)
- `color_hex` - Color in hex format (#RRGGBB)

**Optional Standard Fields:**
- `brand` - Manufacturer name
- `min_temp` / `max_temp` - Nozzle temperature range in °C

**Optional Extended Fields (U1-specific):**
- `bed_min_temp` / `bed_max_temp` - Bed temperature range in °C
- `subtype` - Material variant (Basic, Rapid, HF, Silk, etc.)
- `alpha` - Color transparency (00-FF hex, default: FF)
- `additional_color_hexes` - Additional colors for multicolor spools (up to 4)
- `weight` - Spool weight in grams
- `diameter` - Filament diameter in mm (e.g., 1.75)
- `spool_id` - Positive Spoolman spool ID, as a JSON integer or decimal string.
  With SpoolLink enabled, the printer fetches this spool from the configured
  Spoolman server and applies its filament data. The scanned card UID is also
  linked to that spool using SpoolLink's configured tag store. The ID takes
  precedence over an existing UID association. An invalid ID is rejected; a
  missing or unavailable spool reports an error instead of resolving another
  spool through the UID. Tags without this field keep the normal UID lookup.

## Existing Spoolman Tags

Existing OpenSpool tags such as the following work without rewriting them,
with either the built-in NFC reader or OpenRFID:

```json
{"protocol":"openspool","brand":"Spoolman","spool_id":"42"}
```

Enable Spoolman/SpoolLink in Firmware Configuration and set the server URL to
the same Spoolman instance that issued the IDs. The `brand` field does not
control lookup; any valid OpenSpool payload containing `spool_id` requests that
spool. No hard-coded server address or external payload-forwarding service is
used. The tag's filament fields remain the initial scan data until SpoolLink
successfully applies the server's filament data. If SpoolLink is disabled,
only those tag fields are used.

The default `card_uids` tag store works with older Spoolman servers. If using
the `native` store, upstream's requirement for Spoolman v0.27.0 or newer still
applies. UID linking updates Spoolman; it does not write to the physical tag.
To change which spool these tags select, update their embedded ID: manual UID
reassignment alone will be overridden by that ID on the next scan.

Internally, `OPENSPOOL_SPOOL_ID` carries the requested ID through
`filament_detect`. It is separate from the resolved `SPOOL_ID` so an unverified
tag cannot immediately set the active spool or consumption tracking.

## Snapmaker Orca Naming Convention

Snapmaker Orca requires filaments to follow this naming pattern: `<brand> <type> <subtype>`

Examples: `Generic PLA Basic`, `Elegoo PETG Rapid`
