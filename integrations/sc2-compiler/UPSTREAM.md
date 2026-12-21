# SC2Compiler

SC2Compiler 是 StarCraftIIAgent 维护的集成编译器。项目选择性吸收 NstzJC 的 GalaxyScriptCompiler 0.7.0 源码，用于词法、语法、语义、链接和字节码布局检查。智能体负责项目依赖解析、GUI 行号映射、验证决策、SC2Graph 符号绑定、CLI、MCP 和环境恢复。

SC2Compiler combines selected modules from [NstzJC/GalaxyScriptCompiler 0.7.0](https://github.com/NstzJC/GalaxyScriptCompiler/tree/b8aa80080df844ef1330e45a4458ffcb8e78e298) with the StarCraftIIAgent implementation. The version below identifies the upstream source.

## Attribution and scope

- Revision `b8aa80080df844ef1330e45a4458ffcb8e78e298`
- [Source archive](https://codeload.github.com/NstzJC/GalaxyScriptCompiler/zip/b8aa80080df844ef1330e45a4458ffcb8e78e298) SHA-256 `7590b10e2ed546ddfa9ddcca7c9ad3cfe408e49ecaaaf1d07223c31535cafeaa`
- Original code and documentation copyright 2026 NstzJC under [Apache-2.0](https://github.com/NstzJC/GalaxyScriptCompiler/blob/b8aa80080df844ef1330e45a4458ffcb8e78e298/LICENSE). The [upstream NOTICE](https://github.com/NstzJC/GalaxyScriptCompiler/blob/b8aa80080df844ef1330e45a4458ffcb8e78e298/NOTICE) excludes Blizzard materials from that grant.

See the unmodified [LICENSE](LICENSE) and [NOTICE](NOTICE). The source archive link records provenance only. A checkout contains everything required for the compiler itself.

The [core package](core/galaxy_script_compiler/) includes these 31 upstream Python modules (29 unchanged, `compiler.py` and `lexer.py` modified by StarCraftIIAgent for guarded function syntax tree replay and faster ASCII identifier scanning) and the original `tables.json` with grammar and native signature data.

`addressing.py`, `arm_layout.py`, `backend.py`, `bytecode.py`, `compiler.py`, `control_flow.py`, `diagnostic_context.py`, `diagnostics.py`, `editor_diagnostics.py`, `emission.py`, `expressions.py`, `identity.py`, `include_paths.py`, `inline_body.py`, `inline_scan.py`, `input_evidence.py`, `jump_bounds.py`, `jump_conditions.py`, `layout_sequence.py`, `layout_trace.py`, `lexer.py`, `linker.py`, `nested_arms.py`, `optimizations.py`, `record_emit.py`, `record_layout.py`, `record_optimize.py`, `record_stream.py`, `source_text.py`, `symbols.py`, `typesys.py`.

StarCraftIIAgent supplies the package entry point `__init__.py` and replaces upstream library discovery with the host contract in `official.py`. The latter retains the upstream editor digest and build identifier. For matching builds, `bindings.sha256` stores only 1,038 distinct SHA-256 digests of UTF-8 normalized script name, NUL and the lowercase content digest. Names use the upstream catalog key in lowercase after the final `/base.sc2data/`. No Blizzard scripts, trigger definitions, localized content or upstream catalog are included. The standalone CLI, map builder, archive utilities and network clients are omitted.

The [adapter](../sc2-editor-mcp/src/sc2_mcp/sc2_compiler_adapter.py) verifies the selected core before import. Its pinned SHA-256 covers the sorted relative file paths, each followed by NUL and the binary SHA-256 of that file. The [validation layer](../sc2-editor-mcp/src/sc2_mcp/sc2_compiler_validation.py) and [symbol binding](../sc2-editor-mcp/src/sc2_mcp/sc2_compiler_bindings.py) are maintained here. See the [workflow](../../wiki/guides/trigger-pipeline.md) and [recovery guide](../../setup.en.md#environment-recovery).
