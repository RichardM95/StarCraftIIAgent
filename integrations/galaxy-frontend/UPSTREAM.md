# Galaxy compiler frontend provenance

The `upstream/` directory is copied without modification from
`sc2-arcade-watcher/sc2-galaxy-toolkit`, package `sc2-galaxy-lang/src`, commit
`95d1ff82b8e89fb0078c4b8e5e6622271b927b94`.

Source: https://github.com/sc2-arcade-watcher/sc2-galaxy-toolkit/tree/95d1ff82b8e89fb0078c4b8e5e6622271b927b94/packages/sc2-galaxy-lang

The upstream package manifest declares the MIT license. The downloaded
revision contains no separate license text. Preserve this provenance and
all source notices when redistributing; the adapter does not claim authorship
of the upstream compiler. Workspace adapter author: 扯蛋虾米.

This frontend checks syntax and types; it is not the Blizzard compiler or VM.

The adapter in `bridge.ts` corrects numeric literal comparison symmetry in the
pinned checker (`0 <= value` and `value >= 0`). It leaves assignment conversions
and nonnumeric comparisons unchanged. The vendored sources remain unmodified.
