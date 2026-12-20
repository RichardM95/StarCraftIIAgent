# Example Library Profile (Bundled Defaults)

The bundled attack-wave scaling scripts default to the historical `AeonOfIhanrii` library profile below. **Do not assume this profile applies to other projects** — always inspect the target map's active dependency libraries and override library, function, and parameter IDs via CLI options (`--help`) when they differ.

## Native & Bundled Library IDs

- `AIAttackWaveAddUnits4`: native GUI function `Ntve:253D7FAD`.
- Four quantity parameter definitions in Editor semantic difficulty order:
  - Easy: `24D9A2D7`
  - Normal: `B52CD455`
  - Hard: `AD14DE85`
  - Expert/Brutal: `A166DBF3`
  (Serialized parameter-reference order can differ — bind by `ParameterDef`, never by position. The unit gamelink parameter is excluded.)
- Flexible wave action: `67AA1763:6EB258E9` (unit-count parameter: `E7457FB6`).
- Integer modifier function: `67AA1763:4F54E5A0` (input parameter: `4D4D221F`).

The transformation wraps both literal values and existing expressions (such as difficulty-value functions) and is idempotent: an existing call to the configured modifier is retained and never nested again.
