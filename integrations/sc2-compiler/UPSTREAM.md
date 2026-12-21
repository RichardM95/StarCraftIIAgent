# SC2Compiler

SC2Compiler is the StarCraftIIAgent integration of [NstzJC/GalaxyScriptCompiler 0.7.0](https://github.com/NstzJC/GalaxyScriptCompiler/tree/b8aa80080df844ef1330e45a4458ffcb8e78e298). The integration adapter and tests are maintained in StarCraftIIAgent.

- Revision `b8aa80080df844ef1330e45a4458ffcb8e78e298`
- [Source archive](https://codeload.github.com/NstzJC/GalaxyScriptCompiler/zip/b8aa80080df844ef1330e45a4458ffcb8e78e298) SHA-256 `7590b10e2ed546ddfa9ddcca7c9ad3cfe408e49ecaaaf1d07223c31535cafeaa`
- Code and table digest `45915ca304d029b50b7c6f0eaef6c669d2ac9d3d970a451ac8ad2d314894b0c5` uses the relative path, NUL and binary SHA-256 of each file in sorted path order.
- Original code and documentation copyright 2026 NstzJC under [Apache-2.0](https://github.com/NstzJC/GalaxyScriptCompiler/blob/b8aa80080df844ef1330e45a4458ffcb8e78e298/LICENSE). The [upstream NOTICE](https://github.com/NstzJC/GalaxyScriptCompiler/blob/b8aa80080df844ef1330e45a4458ffcb8e78e298/NOTICE) excludes Blizzard materials from that grant.

No upstream archive, code, table, game asset or native signature database is distributed with this adapter. The user supplies the original ZIP locally. The installer extracts only the Python package and parser tables to ignored local storage. It keeps the original ZIP there for a bounded recovery attempt and catalog metadata checks. Never commit this cache.

Use `python tools/sc2-compiler.py --archive <local-zip> --ui-language en` to prepare a local copy, then omit `--archive` to verify it. A different ZIP or modified installation fails verification. Repair stages verified replacements and preserves damaged files under `.runtime/recovery/`. Use `env --repair --compiler-archive <local-zip>` or set `SC2_AGENT_COMPILER_ARCHIVE` for initial setup and migration. The router also accepts `python tools/sc2.py compiler`. Repair can reuse a verified local ZIP from an earlier installation without modifying the original. No automatic network downloads occur.

The compiler receives only the actual entry and controlled virtual files. Game libraries come from the current workspace dependency graph. The host uses document layout only when the local editor digest and loaded script hashes match the pinned catalog. Other cases retain detached estimates. Missing function bodies and cyclic includes block validation. Keep new layout rules advisory until matched editor fixtures cover valid, invalid and boundary cases. See [workflow](../../wiki/guides/trigger-pipeline.md).
