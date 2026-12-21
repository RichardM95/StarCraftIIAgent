from __future__ import annotations
from collections import Counter
from dataclasses import dataclass, asdict, field
from typing import Optional

from .input_evidence import LIBRARY_ISSUES, summarize
from .identity import CHECKER_SHA256
from . import diagnostic_context, editor_diagnostics

SUMMARY_DIAGNOSTICS = 30
SUMMARY_LINE_LENGTH = 500
SUMMARY_DETAIL_LENGTH = 2048

# Standard Galaxy compiler error codes (0x20070002 .. 0x2007008a) with English and Chinese diagnostics.
ERROR_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "e_divByZero": (
        "Division by zero during constant evaluation",
        "常量表达式求值时除数为零，请检查除数及 fixed 舍入。",
    ),
    "unknown_mod_parents": (
        "Mounted package has no dependency metadata",
        "请提供含 DocumentInfo 的相应模组或补齐构建目录中的父依赖记录。",
    ),
    "unresolved_mod_dependency": (
        "Mod dependency could not be resolved",
        "请核对 DocumentInfo 的模组声明。按 dependencies.required 补齐本地路径及文件，或提供区服、版本与内容摘要均已核验的本机副本后重查。",
    ),
    "unresolved_external": (
        "Declaration unavailable in the loaded Galaxy sources",
        "先补齐缺失的库并重查，再判断此名称是否拼错。",
    ),
    "unresolved_function_declaration": (
        "No visible declaration for this function at the call site",
        "调用处未找到可见的函数声明。请检查函数名，并确认前置依赖已提供、声明在调用前可见。",
    ),
    "missing_static_function_body": (
        "File-private function declared but no definition found in its file",
        "已找到 static 函数声明。请在声明所在的同一份 Galaxy 文件中提供函数体。",
    ),
    "unregistered_native_call": (
        "This native declaration does not register a callable engine function",
        "已看到 native 声明，但引擎未注册此函数。请检查 native 名称和所用的引擎版本。",
    ),
    "e_identiferTruncated": (
        "Identifier truncated",
        "标识符已截断，请缩短变量或函数名。",
    ),
    "e_internalGalaxyError": (
        "Internal Galaxy compiler error",
        "Galaxy 编译器内部错误。请检查单个词元是否过长，例如达到 2,048 字节的标识符。",
    ),
    "e_mangleOverflow": (
        "Type name mangling overflow",
        "类型签名过长导致名称修饰溢出，请简化嵌套数组或函数签名。",
    ),
    "e_stateStackOverflow": (
        "Parser state stack overflow (nesting too deep)",
        "语法嵌套过深导致分析栈溢出，请拆分表达式或代码块。",
    ),
    "e_syntaxError": (
        "Syntax error",
        "语法错误。注意 Galaxy 特殊限制：所有局部变量必须在函数体最顶部声明；if/while/for 语句体必须使用花括号 { }；不支持裸表达式语句。",
    ),
    "e_noMemory": (
        "Out of compiler memory",
        "编译器内存不足。嵌套过深也可能耗尽语法栈，请尝试拆分表达式或语句块。",
    ),
    "e_badLValue": (
        "Expression is not a valid l-value (cannot be assigned to)",
        "赋值左侧不是有效的左值（只能对非 const 变量、数组元素或结构体成员赋值）。",
    ),
    "e_badParameterType": (
        "Invalid parameter type (arrays and structs cannot be passed by value)",
        "无效的函数参数类型：Galaxy 不允许按值传递数组或结构体，请改用 arrayref<T> 或 structref<S>。",
    ),
    "e_cantFindInclude": (
        "Cannot find included Galaxy script file",
        "找不到 include 指定的 .galaxy 文件，请检查路径或通过 --include-dir 指定库目录。",
    ),
    "e_cantTakeAddress": (
        "Cannot create reference (arrayref/structref) to non-lvalue expression",
        "无法对非左值表达式创建 arrayref/structref 引用，请先存入变量。",
    ),
    "e_constAssigned": (
        "Cannot assign to a const variable",
        "不能修改 const 常量变量。",
    ),
    "e_constInitRequired": (
        "const variable must be initialized at declaration",
        "const 常量在声明时必须提供初始值。",
    ),
    "e_constNotAllowedHere": (
        "const qualifier not allowed here or non-constant initializer for const primitive",
        "此处不允许使用 const，或 const 基础类型（bool/byte/char/fixed/int）必须用编译期常量初始化。",
    ),
    "e_derefNotPointer": (
        "Cannot dereference non-pointer type",
        "不能对非引用类型解引用。",
    ),
    "e_expectedArrayIndex": (
        "Expected array index expression",
        "缺少数组下标表达式。",
    ),
    "e_expectedBoolExpr": (
        "Expected boolean expression",
        "期望布尔表达式。注意 Galaxy 中 && 和 || 两侧必须严格为 bool 类型，不能直接写 int 或 unit。",
    ),
    "e_expectedCloseBrace": (
        "Expected closing brace '}'",
        "缺少右花括号 '}'。",
    ),
    "e_expectedComma": (
        "Expected comma ','",
        "缺少逗号 ','。",
    ),
    "e_expectedConstExpr": (
        "Expected compile-time constant expression (e.g. for array size)",
        "期望编译期常量表达式（数组长度必须是正整数常量或 const int）。",
    ),
    "e_expectedExpr": (
        "Expected expression",
        "缺少表达式。",
    ),
    "e_expectedFieldName": (
        "Expected struct field name",
        "期望结构体字段名。",
    ),
    "e_expectedFieldType": (
        "Expected struct field type",
        "期望结构体字段类型。",
    ),
    "e_expectedFuncBody": (
        "Expected function body '{ ... }' or ';'",
        "函数声明后缺少函数体 '{ ... }' 或分号 ';'。",
    ),
    "e_expectedInclude": (
        "Expected string literal path after 'include'",
        "include 关键字后必须跟双引号字符串路径，例如 include \"TriggerLibs/natives\"（无需分号）。",
    ),
    "e_expectedIntType": (
        "Expected integer type (int or byte) for bitwise/shift operator",
        "位运算（& | ^）和移位运算（<< >>）的操作数必须是 int 或 byte 类型。",
    ),
    "e_expectedLeftParen": (
        "Expected '('",
        "缺少左括号 '('。",
    ),
    "e_expectedNativeName": (
        "Expected native function name",
        "native 声明缺少函数名（或该名称未注册为引擎原生函数）。",
    ),
    "e_expectedOpenBrace": (
        "Expected '{' (Galaxy requires braces for function/if/while/for/do bodies)",
        "缺少左花括号 '{'（Galaxy 中 if/else/while/for/do 语句块必须加花括号）。",
    ),
    "e_expectedParams": (
        "Expected parameter list",
        "期望函数参数列表。",
    ),
    "e_expectedRefArray": (
        "arrayref<T> requires a typedef'd array type",
        "arrayref<T> 的尖括号内必须是已 typedef 的数组类型。",
    ),
    "e_expectedRefFunc": (
        "funcref<F> requires a declared function name",
        "funcref<F> 的尖括号内必须是已声明的函数名。",
    ),
    "e_expectedRefStruct": (
        "structref<S> requires a declared struct type",
        "structref<S> 的尖括号内必须是已声明的 struct 类型名。",
    ),
    "e_expectedReturn": (
        "Non-void function requires a return value",
        "非 void 函数需要匹配类型的返回值。请检查函数体末尾的有效语句和各分支，已有 return 后再放语句也可能触发此错。",
    ),
    "e_expectedRightParen": (
        "Expected ')'",
        "缺少右括号 ')'。",
    ),
    "e_expectedSemicolon": (
        "Expected semicolon ';'",
        "缺少分号 ';'。",
    ),
    "e_expectedStructIdent": (
        "Expected struct identifier",
        "struct 关键字后缺少结构体名称。",
    ),
    "e_expectedType": (
        "Expected type name",
        "期望类型名。",
    ),
    "e_expectedTypedefIdent": (
        "Expected new identifier for typedef",
        "typedef 缺少新的类型别名。",
    ),
    "e_expectedTypedefType": (
        "Expected source type for typedef",
        "typedef 缺少源类型。",
    ),
    "e_expectedUnusedFuncName": (
        "Function name already used by another symbol (variable/typedef)",
        "函数名已被其他符号（变量或类型名）占用。",
    ),
    "e_expectedUnusedGlobalName": (
        "Global variable name already declared",
        "全局变量名已存在，不能重复声明。",
    ),
    "e_globalsTooLarge": (
        "Global variables exceed maximum memory limit",
        "全局变量总内存超出限制。",
    ),
    "e_illegalArraySize": (
        "Array size must be a positive integer (> 0)",
        "数组长度必须是大于 0 的正整数常量。",
    ),
    "e_illegalCharacter": (
        "Illegal character or invalid character literal",
        "非法字符或无效字符字面量。",
    ),
    "e_illegalEscapeSeq": (
        "Illegal escape sequence in string or char literal",
        "字符串或字符字面量中的转义序列非法（仅支持 \\\" \\' \\? \\\\ \\a \\b \\f \\n \\r \\t \\v \\xHH \\OOO）。",
    ),
    "e_illegalIndex": (
        "Array index must be of type 'int'",
        "数组下标必须是 int 类型（不支持 fixed/byte 等其他类型直接作为下标）。",
    ),
    "e_illegalOctal": (
        "Illegal digit in octal integer literal",
        "八进制整数字面量中包含非法数字（只能包含 0-7）。",
    ),
    "e_localsTooLarge": (
        "Local variables in function exceed 32767 bytes limit",
        "单个函数内的局部变量总大小超过 32767 字节上限。",
    ),
    "e_nativeMismatch": (
        "Native function signature does not match SC2 engine definition",
        "native 函数声明的返回值或参数列表与星际2引擎内置签名不匹配。",
    ),
    "e_newlineConst": (
        "Unclosed string or character literal (newline in constant)",
        "字符串或字符常量未闭合（字面量中不能直接换行）。",
    ),
    "e_noBulkCopy": (
        "Bulk copy of arrays or structs (> 4 bytes) is not supported in Galaxy",
        "Galaxy 不支持数组或结构体的整体赋值/返回（大于 4 字节的类型必须逐字段赋值或使用引用）。",
    ),
    "e_noForwardSupport": (
        "Forward declaration of structs is not supported in Galaxy",
        "Galaxy 不支持结构体前向声明（struct Foo;），必须直接给出完整定义。",
    ),
    "e_noImplicitCast": (
        "No implicit type conversion available",
        "无法隐式类型转换。常见错误：fixed 不能隐式转为 int（需用 FixedToInt）；string/text/int 之间不能隐式转换。",
    ),
    "e_noNestedFunc": (
        "Nested function or funcref-of-funcref is not supported",
        "不支持嵌套函数或将 funcref 作为 funcref 的参数类型。",
    ),
    "e_noNestedStruct": (
        "Nested struct definitions or duplicate struct fields are not allowed",
        "不允许嵌套定义 struct 或重复定义结构体。",
    ),
    "e_notArray": (
        "Subscript operator '[]' applied to non-array type",
        "对非数组（且非 arrayref）类型使用了下标运算符 []。",
    ),
    "e_notFunction": (
        "Call operator '()' applied to non-function expression",
        "对非函数（且非 funcref）符号使用了函数调用 ()。",
    ),
    "e_notStruct": (
        "Member access '.' applied to non-struct type",
        "对非结构体（且非 structref）类型使用了成员访问 '.'。",
    ),
    "e_notStructField": (
        "Struct does not have the referenced field",
        "结构体中不存在该成员变量。",
    ),
    "e_noVoidVars": (
        "Variables, struct fields, and parameters cannot have type 'void'",
        "变量、结构体成员或函数参数不能声明为 void 类型。",
    ),
    "e_numericOverflow": (
        "Integer literal overflows 32-bit signed integer (max 2147483647)",
        "整数字面量超出 32 位有符号整数上限（0x7FFFFFFF / 2147483647）。",
    ),
    "e_oldStyleDimension": (
        "C-style array dimension after identifier is not allowed in Galaxy (use 'int[10] a;' instead of 'int a[10];')",
        "Galaxy 不支持 C 风格数组声明 'int a[10];'，必须把维度写在类型后面：'int[10] a;'！",
    ),
    "e_paramCountMismatch": (
        "Wrong number of arguments in function call",
        "函数调用的参数数量与声明不匹配。",
    ),
    "e_paramTypeMismatch": (
        "Argument type does not match parameter type",
        "函数调用的实参类型与形参类型不匹配（且无法隐式转换）。",
    ),
    "e_prototypeMismatch": (
        "Function definition does not match its earlier prototype declaration",
        "函数定义与先前的函数原型声明（返回类型或参数列表）不一致。",
    ),
    "e_callbackMismatch": (
        "Callback signature mismatch",
        "回调函数签名不匹配。",
    ),
    "callback_signature_mismatch": (
        "Function signature does not match the callback type",
        "请核对回调的返回类型、参数个数和每个参数的类型。普通调用允许的隐式转换不适用于回调签名匹配。",
    ),
    "e_redefinedField": (
        "Duplicate field name in struct",
        "结构体中存在重复的字段名。",
    ),
    "e_redefinedFuncName": (
        "Function name already defined (redefinition or conflicts with native)",
        "函数名已定义（重复实现或与 native 函数重名）。",
    ),
    "e_redefinedParam": (
        "Duplicate parameter or local variable name in function",
        "函数参数或局部变量名重复。",
    ),
    "e_registerUsageOverflow": (
        "Expression too complex (register usage overflow)",
        "表达式过于复杂导致编译器寄存器溢出。",
    ),
    "e_requireStruct": (
        "Member access '.' requires a struct or structref on the left-hand side",
        "成员访问 '.' 左侧必须是 struct 或 structref 类型。",
    ),
    "e_scriptTooLarge": (
        "Instruction starts at or beyond the 8 MiB bytecode limit",
        "字节码指令起始偏移达到 8 MiB 上限。可用循环或共享函数减少重复代码，缩短注释不会减少字节码。",
    ),
    "e_tooManyFunctions": (
        "Too many functions defined",
        "定义的函数总数超过上限。",
    ),
    "e_typecastError": (
        "Invalid type conversion / reference cast",
        "无效的类型转换或引用转换。",
    ),
    "e_typeMismatch": (
        "Type mismatch in operator or expression",
        "运算符两侧操作数类型不匹配（例如位运算两侧类型不同，或对非 int/fixed 使用一元负号）。",
    ),
    "e_jumpOutOfBounds": (
        "Relative jump exceeds the signed 16-bit bytecode range",
        "跳转距离超出 16 位有符号范围。可把分支或循环中的连续操作拆到辅助函数，再复查偏移。",
    ),
    "e_undefFunction": (
        "Function declared but no definition found in the loaded sources",
        "已找到函数声明，但本次加载的源码中未找到函数体。请检查是否已提供包含实现的依赖，或补上函数定义。",
    ),
    "e_unexpectedBreak": (
        "'break' statement outside of a loop",
        "break 语句只能出现在 while / for / do-while 循环体内。",
    ),
    "e_unexpectedComment": (
        "C-style block comment '/* ... */' is not supported in Galaxy (use '//' line comments)",
        "Galaxy 不支持块注释 '/* ... */'，请改用单行注释 '//'！",
    ),
    "e_unexpectedContinue": (
        "'continue' statement outside of a loop",
        "continue 语句只能出现在 while / for / do-while 循环体内。",
    ),
    "e_unexpectedDirective": (
        "Preprocessor directives ('#include', '#define', etc.) are not supported in Galaxy",
        "Galaxy 不支持 '#' 预处理指令（如 #include / #define），引入文件请用 include \"路径\"（无 # 号）。",
    ),
    "e_unexpectedGoto": (
        "'goto' is not supported in Galaxy",
        "Galaxy 不支持 goto 语句。",
    ),
    "e_unexpectedNew": (
        "'new' operator is not supported in Galaxy",
        "Galaxy 不支持 new 运算符（无动态堆分配）。",
    ),
    "e_unexpectedOperator": (
        "Operators '++' and '--' are not supported in Galaxy (use '+= 1' / '-= 1')",
        "Galaxy 不支持自增/自减运算符 '++' 和 '--'，请改用 'x += 1' 或 'x -= 1'！",
    ),
    "e_unexpectedReturn": (
        "Void function cannot return a value",
        "void 函数不能返回表达式值（请只写 'return;'）。",
    ),
    "e_unexpectedSign": (
        "'signed' and 'unsigned' qualifiers are not supported in Galaxy",
        "Galaxy 不支持 signed / unsigned 类型修饰符。",
    ),
    "e_unexpectedSwitch": (
        "'switch' statement is not supported in Galaxy (use 'if / else if / else')",
        "Galaxy 不支持 switch 语句，请改用 if / else if / else！",
    ),
    "e_unreachableCode": (
        "Unreachable code after return/break/continue",
        "警告：return / break / continue 之后存在不可达代码。",
    ),
    "e_noGlobalMemory": (
        "Global variables and string literals reach the 16 MiB storage limit",
        "全局存储达到 16 MiB 上限。请检查大型数组和重复的字符串字面量。",
    ),
    "e_errorParsingStruct": (
        "Error parsing struct definition",
        "解析 struct 定义时出错。",
    ),
    "e_errorParsingFunction": (
        "Error parsing function definition",
        "解析函数定义时出错。",
    ),
    "e_errorParsingParameter": (
        "Error parsing function parameter",
        "解析函数参数时出错。",
    ),
    "e_errorNativeReturnType": (
        "Error parsing native function return type",
        "解析 native 函数返回类型时出错。",
    ),
    "e_errorFuncOrVar": (
        "Error parsing function or variable declaration",
        "解析函数或变量声明时出错。",
    ),
    "e_errorNativeFunc": (
        "Error parsing native function declaration",
        "解析 native 函数声明时出错。",
    ),
    "e_errorInitializingVar": (
        "Error initializing variable",
        "解析变量初始化表达式时出错。",
    ),
    "e_expectedTypedefSemicolon": (
        "Expected ';' at end of typedef declaration",
        "typedef 声明末尾缺少分号 ';'。",
    ),
    "e_expectedStructSemicolon": (
        "Expected ';' after struct definition",
        "struct 定义末尾缺少分号 ';'。",
    ),
    "e_expectedNativeSemicolon": (
        "Expected ';' at end of native declaration",
        "native 声明末尾缺少分号 ';'。",
    ),
    "e_expectedReturnSemicolon": (
        "Expected ';' at end of return statement",
        "return 语句末尾缺少分号 ';'。",
    ),
    "e_expectedForSemicolon": (
        "Expected ';' inside 'for' header",
        "for 循环头中缺少分号 ';'。",
    ),
    "e_expectedDoWhileSemicolon": (
        "Expected ';' after 'do { ... } while (...)'",
        "do-while 语句末尾缺少分号 ';'。",
    ),
    "e_expectedStructOpenBrace": (
        "Expected '{' to open struct body",
        "struct 名称后缺少左花括号 '{'。",
    ),
    "e_noDataRefGlobals": (
        "arrayref<T> and structref<S> cannot be used as globals, struct fields, or function return types",
        "arrayref<T> 和 structref<S> 不能作为全局变量、结构体字段或函数返回值（仅可用于函数参数或局部变量）。",
    ),
    "e_unableParseFixed": (
        "Fixed-point literal out of range (32-bit 20.12 signed fixed: -524288.0 to 524287.99975)",
        "警告：fixed 定点数字面量超出范围（32位 20.12 有符号定点数，约 -524288.0 ~ 524287.99975）。",
    ),
}


@dataclass
class Diagnostic:
    severity: str          # "error" or "warning"
    code: str              # Galaxy error code name, e.g. "e_oldStyleDimension"
    code_id: Optional[int] # None for a checker-only diagnostic
    file: str
    line: int
    column: int
    message: str
    hint_zh: str
    detail: Optional[str] = None
    source_line: Optional[str] = None
    category: str = "source"  # source | dependency | context | generation
    reason: Optional[str] = None  # Specific cause when retaining an original Galaxy diagnostic code
    trigger_object: Optional[str] = None  # TriggerData object that emitted this generated Galaxy line
    xml_path: Optional[str] = None  # Relative XML path inside the object when generation fails
    expression: dict | None = None  # Expression location when distinct from the editor diagnostic
    editor_line: int | None = None  # Separate verified editor panel location, when known
    editor_reported: bool | None = None  # Predicted parser callback, independent of panel visibility
    editor_order: int | None = None  # Interleave errors and warnings in one compilation
    editor_code: str | None = None  # Parser error before checker-only recovery
    argument_origin: dict | None = None  # Specific parameter inside the generating call

    def to_dict(self) -> dict:
        d = asdict(self)
        if d["detail"] is None:
            del d["detail"]
        if d["source_line"] is None:
            del d["source_line"]
        if d["reason"] is None:
            del d["reason"]
        if d["trigger_object"] is None:
            del d["trigger_object"]
        if d["xml_path"] is None:
            del d["xml_path"]
        if d["expression"] is None:
            del d["expression"]
        if d["editor_line"] is None:
            del d["editor_line"]
        if d["editor_reported"] is None:
            del d["editor_reported"]
        if d["editor_order"] is None:
            del d["editor_order"]
        if d["editor_code"] is None:
            del d["editor_code"]
        if d["argument_origin"] is None:
            del d["argument_origin"]
        return d

    def format_human(self) -> str:
        loc = f"{self.file}:{self.line}:{self.column}"
        extra = f" ({self.detail})" if self.detail else ""
        out = f"[{self.severity.upper()}][{self.category}] {loc}: {self.code} - {self.message}{extra}"
        if self.source_line is not None:
            out += f"\n    | {self.source_line}"
            if self.column > 0:
                out += f"\n    | {' ' * (self.column - 1)}^"
        if self.hint_zh:
            out += f"\n    -> {self.hint_zh}"
        if self.trigger_object:
            out += f"\n    [Triggers] {self.trigger_object}"
            if self.xml_path:
                out += f" / {self.xml_path}"
        if self.argument_origin:
            out += f"\n    [Parameter] {self.argument_origin['trigger_object']}"
            if self.argument_origin.get("xml_path"):
                out += f" / {self.argument_origin['xml_path']}"
        return out


def _clip_diagnostic(row: dict) -> bool:
    """Bound summary text while keeping the original coordinates and code."""
    shortened = False
    line = row.get("source_line", "")
    if len(line) > SUMMARY_LINE_LENGTH:
        start = min(len(line) - SUMMARY_LINE_LENGTH, max(0, row["column"] - 1 - SUMMARY_LINE_LENGTH // 2))
        row["source_line"] = line[start:start + SUMMARY_LINE_LENGTH]
        row["source_line_start_column"] = start + 1
        shortened = True
    for field_name in ("detail", "message", "hint_zh"):
        text = row.get(field_name, "")
        if len(text) > SUMMARY_DETAIL_LENGTH:
            row[field_name] = text[:SUMMARY_DETAIL_LENGTH - 1] + "…"
            shortened = True
    return shortened


def _layout_gap(name: str, count: int, records: list[dict]) -> dict:
    """Keep per-body evidence in stats, with a bounded summary for every client."""
    gap = {"id": name, "count": count}
    if not records:
        return gap
    gap["first"] = {k: v for k, v in records[0].items() if k != "blockers"}
    occurrences = Counter()
    affected = Counter()
    for record in records:
        seen = set()
        for blocker in record.get("blockers", ()):
            if "first_blocker" not in gap:
                gap["first_blocker"] = blocker
            key = blocker["reason"], blocker["operation"]
            occurrences[key] += blocker.get("count", 1)
            seen.add(key)
        affected.update(seen)
    if affected:
        top = sorted(affected, key=lambda key: (-affected[key], -occurrences[key], key))[:5]
        gap["blocker_counts"] = [
            dict(reason=k[0], operation=k[1], count=occurrences[k], records=affected[k]) for k in top
        ]
    return gap


@dataclass
class CheckResult:
    ok: bool
    file: str
    errors: list[Diagnostic]
    warnings: list[Diagnostic]
    stats: dict
    verified: bool = False
    status: str = "failed"  # "frontend_ok" | "incomplete" | "failed"
    dependencies: dict = field(default_factory=dict)
    coverage: dict = field(default_factory=dict)
    source: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._expose_dependencies()

    def _expose_dependencies(self) -> None:
        # Map inputs may attach the library report after creating an entry error.
        libraries = self.dependencies.get("official_libraries") or {}
        self.dependencies["required"] = libraries.get("required", [])
        self.dependencies["recovery"] = libraries.get("recovery", {})

    def refresh_status(self) -> None:
        """Derive all three verdict fields from the work actually completed."""
        self._expose_dependencies()
        self.ok = not self.error_count
        self.verified = (
            self.ok and self.dependencies["complete"]
            and not self.dependencies["inferred_externs"]
            and self.coverage["referenced_functions_defined"]
            and self.coverage.get("trigger_generation", True)
            and self.coverage.get("input_integrity", True)
            and self.coverage.get("input_requirements", True)
            and self.coverage.get("prior_passes_verified", True)
            and self.dependencies.get("official_libraries", {}).get("lock_matches", True)
        )
        self.status = "failed" if not self.ok else ("frontend_ok" if self.verified else "incomplete")

    @property
    def error_count(self) -> int:
        """Include diagnostics suppressed by the compiler's storage limit."""
        return len(self.errors) + self.stats.get("suppressed_errors", 0)

    def _stages(self, *, frontend_gaps: bool, library_gaps: bool) -> dict[str, str]:
        """Separate a diagnosed rejection from work skipped after an earlier error."""
        codes = {d.code for d in self.errors}
        backend = {"e_undefFunction", "e_jumpOutOfBounds", "e_scriptTooLarge"}
        frontend_errors = [d for d in self.errors if d.code not in backend]
        deps = self.dependencies
        if any(d.category == "dependency" for d in frontend_errors):
            dependencies = "failed"
        elif not library_gaps and deps.get("complete") and not deps.get("inferred_externs"):
            dependencies = "passed"
        else:
            dependencies = "partial"
        if not self.coverage.get("parser_lalr1"):
            frontend = "not_run"
        elif any(d.category != "dependency" for d in frontend_errors) or self.stats.get("suppressed_errors"):
            frontend = "failed"
        elif frontend_errors or frontend_gaps or dependencies != "passed":
            frontend = "partial"
        else:
            frontend = "passed"

        stages = dict(frontend=frontend, dependencies=dependencies, linking="not_run",
                      jump_offsets="not_run", bytecode_size="not_run")
        if frontend_errors or frontend in ("not_run", "failed"):
            return stages
        if "e_undefFunction" in codes or deps.get("undefined_functions"):
            stages["linking"] = "failed"
        elif (self.coverage.get("link_analysis") and self.coverage.get("referenced_functions_defined")
              and not self.stats.get("uncertain_links") and dependencies == "passed"):
            stages["linking"] = "passed"
        else:
            stages["linking"] = "partial"
        if "e_jumpOutOfBounds" in codes:
            stages["jump_offsets"] = "failed"
        elif self.coverage.get("jump_offset_bounds"):
            stages["jump_offsets"] = "passed" if self.stats.get("jump_offsets_checked") else "not_applicable"
        else:
            stages["jump_offsets"] = "partial"
        if "e_scriptTooLarge" in codes:
            stages["bytecode_size"] = "failed"
        elif self.coverage.get("bytecode_size_limit_8mb"):
            stages["bytecode_size"] = "passed"
        elif "bytecode" in self.stats:
            stages["bytecode_size"] = "partial"
        return stages

    @property
    def verification(self) -> dict:
        """Return a compact, shared account of input and modeled compilation coverage."""
        evidence = summarize(self)
        gaps = [{"id": issue} for issue in evidence["issues"]]
        if self.coverage.get("parser_lalr1") and not self.dependencies.get("builtin_natives_loaded"):
            gaps.append({"id": "native_registry_disabled"})
        for boundary in self.editor_verification_boundaries()["triggered_in_this_run"]:
            if boundary["id"] not in evidence["issues"]:
                gaps.append({k: v for k, v in boundary.items() if k in ("id", "count")})
        stages = self._stages(frontend_gaps=bool(gaps), library_gaps=not LIBRARY_ISSUES.isdisjoint(evidence["issues"]))
        if not self.dependencies.get("complete"):
            gaps.append({"id": "incomplete_dependencies"})
        if self.dependencies.get("inferred_externs"):
            gaps.append({"id": "inferred_externs", "count": len(self.dependencies["inferred_externs"])})
        # A checker limit invalidates the whole layout even when an earlier
        # approximation supplied complete-looking counters. Keep frontend and
        # positively diagnosed failures independent of the interruption.
        interrupted = self.stats.get("backend", {}).get("gaps")
        if interrupted:
            gaps.append({"id": "record_layout", "count": len(interrupted), "first": interrupted[0]})
            for stage in ("linking", "jump_offsets", "bytecode_size"):
                if stages[stage] in ("passed", "not_applicable"):
                    stages[stage] = "partial"
        if stages["linking"] == "partial" or self.stats.get("uncertain_links"):
            gap = {"id": "link_analysis"}
            if self.stats.get("uncertain_links"):
                gap["count"] = self.stats["uncertain_links"]
                if self.stats.get("uncertain_link_sites"):
                    gap["first"] = self.stats["uncertain_link_sites"][0]
            gaps.append(gap)
        for index, prior in enumerate(self.source.get("compile_passes", ())[:-1]):
            if not prior["compile_verified"]:
                gaps.append({"id": "prior_compile_pass", "kind": prior["kind"], "pass_index": index,
                             "reasons": prior["gaps"], "first_blocker": prior.get("first_blocker")})
        products = self.source.get("trigger_generation", {}).get("library_products", ())
        for index, prior in enumerate(products[:-1]):
            if not prior.get("compile_verified", not prior["gaps"]):
                gaps.append({"id": "prior_library_product", "kind": prior["slot"], "product_index": index,
                             "entry": prior["entry"], "reasons": prior["gaps"],
                             "first_blocker": prior.get("first_blocker")})
        if stages["jump_offsets"] == "partial":
            sites = self.stats.get("jump_sites", ())
            missing = [site for site in sites if site.get("offset") is None]
            gap = {"id": "jump_offset_bounds"}
            if missing:
                gap.update(count=len(missing), first=missing[0])
            gaps.append(gap)
        image = self.stats.get("bytecode", {})
        for name in ("unmeasured_functions", "unmeasured_global_initializers"):
            records = self.stats.get(name, [])
            count = image.get(name, len(records))
            if count:
                gaps.append(_layout_gap(name, count, records))
        return {"input": evidence, "stages": stages, "gaps": gaps,
                "backend": diagnostic_context.backend_summary(self, stages),
                "blockers": diagnostic_context.blockers(self, gaps, stages),
                "truncated": bool(self.stats.get("suppressed_errors"))}

    def _compile_verified(self, verification: dict) -> bool:
        return (self.verified and verification["input"]["complete"] and not verification["gaps"]
                and all(value in ("passed", "not_applicable") for value in verification["stages"].values()))

    @property
    def compile_verified(self) -> bool:
        return self._compile_verified(self.verification)

    def editor_verification_boundaries(self) -> dict:
        """Explicitly report what remains outside local simulation and requires SC2Editor."""
        always = [
            {
                "id": "jump_offset_bounds",
                "reason": "This check did not establish every signed 16-bit jump offset. Inspect the first blocker.",
                "reason_zh": "本次检查未核验全部 16 位跳距，请先查看阻碍项。",
            },
            {
                "id": "bytecode_size_limit_8mb",
                "reason": "The 8 MiB check needs a complete instruction layout. This input could not be fully measured.",
                "reason_zh": "本次未能完整计量所有指令，无法确定是否超过 8 MiB 字节码上限。",
            },
            {
                "id": "runtime_game_data",
                "reason": "GameLink / CatalogFieldPath / UserData / placed object IDs are not validated against runtime XML data.",
                "reason_zh": "GameLink、CatalogFieldPath、UserData 及地图摆放对象 ID 不做运行时数据表存在性校验。",
            },
        ]
        always = [item for item in always if not self.coverage.get(item["id"])]
        triggered = []
        tg = self.source.get("trigger_generation", {})
        if tg.get("custom_ai", {}).get("saved_scripts"):
            triggered.append({
                "id": "custom_ai_saved_scripts",
                "count": len(tg["custom_ai"]["saved_scripts"]),
                "reason": "CustomAI dispatch was generated. Wave bodies use the map's saved AI scripts.",
                "reason_zh": "已生成 CustomAI 分派，波次实现使用图内保存的 AI 脚本。波次修改需在编辑器重建。",
            })
        if tg.get("section_names"):
            triggered.append({
                "id": "section_names", "count": len(tg["section_names"]),
                "reason": "Missing ScriptCode names were recovered from matching campaign GUI declarations.",
                "reason_zh": "部分手写代码所需的名称来自结构一致的官方战役触发器，请在编辑器中核对。",
            })
        if tg.get("session_generated_names"):
            count = len(tg["session_generated_names"])
            triggered.append({
                "id": "session_generated_names",
                "count": count,
                "reason": f"{count} unnamed trigger object(s) used deterministic fallback identifiers; SC2Editor generates random 16-letter names per session.",
                "reason_zh": f"有 {count} 个无名触发器对象使用了确定性 16 字母占位名；SC2Editor 每次会话会随机生成名称。",
            })
        if tg.get("status") == "saved_fallback":
            triggered.append({
                "id": "saved_fallback",
                "reason": "Trigger generation could not complete; checker verified the saved script snapshot instead of current Triggers edits.",
                "reason_zh": "触发器重建未完成，本次仅检查了包内已保存的脚本快照，当前 GUI 改动需在编辑器验证。",
            })
        official = self.dependencies.get("official_libraries") or {}
        missing_mods = len(official.get("unmapped", ()))
        unknown_parents = official.get("unknown_parents", ())
        if unknown_parents:
            triggered.append({
                "id": "unknown_dependency_parents", "count": len(unknown_parents),
                "reason": "Mounted packages have unknown parent dependencies.",
                "reason_zh": "已挂载包缺少父依赖记录，无法确认传递依赖完整性。",
            })
        if missing_mods:
            triggered.append({
                "id": "unmounted_dependencies",
                "count": missing_mods,
                "reason": f"{missing_mods} declared mod dependency/dependencies are unavailable locally.",
                "reason_zh": f"有 {missing_mods} 个声明的模组依赖本地未挂载或未缓存，跨模组符号需在编辑器中核验。",
            })
        if any(w.code == "function_outside_context" for w in self.warnings):
            triggered.append({
                "id": "function_outside_context",
                "reason": "One or more context-sensitive GUI functions (e.g. Picked Unit) were called outside their required ancestor loop.",
                "reason_zh": "存在脱离上下文的触发器函数调用（如在 PickEachUnitInGroup 外使用 Picked Unit），请检查所属循环和生成代码中的临时变量。",
            })
        return {
            "always_require_editor": always,
            "triggered_in_this_run": triggered,
        }

    def concise_warnings(self) -> list[Diagnostic]:
        """Group repeated fallback names while keeping all unrelated diagnostics."""
        names = [d for d in self.warnings if d.code == "session_generated_name"]
        if len(names) < 2:
            return self.warnings
        grouped = Diagnostic(
            "warning", "session_generated_name", None, names[0].file, 0, 0,
            f"{len(names)} unnamed trigger objects use deterministic fallback identifiers",
            "用 --json 查看各对象的名称与标识符。手写代码引用的对象应设置固定名称或 Identifier。",
            category="generation",
        )
        return [d for d in self.warnings if d.code != "session_generated_name"] + [grouped]

    def to_dict(self, *, summary: bool = False, diagnostic_limit: int | None = None) -> dict:
        """Only full reports carry per-object fallback names and dependency locks."""
        if diagnostic_limit is not None and diagnostic_limit < 0:
            raise ValueError("diagnostic_limit must be nonnegative")
        if summary and diagnostic_limit is None:
            diagnostic_limit = SUMMARY_DIAGNOSTICS
        verification = self.verification
        warnings = self.concise_warnings() if summary else self.warnings
        from . import __version__
        report = {
            "checker_version": __version__,
            "checker_sha256": CHECKER_SHA256,
            "layout_backend": verification["backend"]["name"],
            "ok": self.ok,
            "verified": self.verified,
            "compile_verified": self._compile_verified(verification),
            "verification": verification,
            "status": self.status,
            "file": self.file,
            "source": self.source,
            "error_count": self.error_count,
            "warning_count": len(self.warnings),
        }
        for key, items in (("errors", self.errors), ("warnings", warnings)):
            report[key] = [d.to_dict() for d in items[:diagnostic_limit]]
            if len(report[key]) < len(items):
                report[key + "_total"] = len(items)
                verification["truncated"] = True
            if summary:
                for row in report[key]:
                    if _clip_diagnostic(row):
                        verification["truncated"] = True
        report["diagnostic_groups"] = diagnostic_context.group_diagnostics(self, report)
        report["editor_panel"] = editor_diagnostics.project(
            self, warnings, verified=report["compile_verified"], limit=diagnostic_limit)
        if summary:
            generation = self.source.get("trigger_generation", {})
            if (len(generation.get("session_generated_names", ())) > 1 or generation.get("library_products")
                    or generation.get("script_text")):
                compact = dict(generation)
                if compact.get("script_text"):
                    compact.update(diagnostic_context.compact_script_text(compact["script_text"]))
                if len(compact.get("session_generated_names", ())) > 1:
                    compact["session_generated_name_count"] = len(compact.pop("session_generated_names"))
                if compact.get("library_products"):
                    products = []
                    for item in compact["library_products"]:
                        brief = dict(item)
                        for k in ("diagnostics", "loaded_includes", "localized_identifiers", "session_generated_names"):
                            if k in brief:
                                brief[k + "_count"] = len(brief.pop(k))
                        products.append(brief)
                    compact["library_products"] = products
                report["source"] = {**self.source, "trigger_generation": compact}
            report["dependencies"] = {
                **diagnostic_context.compact_dependencies(self.dependencies),
                "complete": self.dependencies.get("complete", False),
                "loaded_includes_count": self.stats.get("loaded_includes_count", 0),
                "external_symbols_count": self.stats.get("external_symbols_count", 0),
            }
            if self.dependencies.get("undefined_functions"):
                report["dependencies"]["undefined_function_count"] = len(self.dependencies["undefined_functions"])
            if self.dependencies.get("input_requirements"):
                report["dependencies"]["input_requirements"] = self.dependencies["input_requirements"]
            if self.coverage.get("bytecode_size_limit_8mb") and not self.stats.get("backend", {}).get("gaps"):
                report["stats"] = {"bytecode": self.stats["bytecode"]}
        else:
            report.update(dependencies=self.dependencies, coverage=self.coverage,
                          editor_verification_boundaries=self.editor_verification_boundaries(), stats=self.stats)
        return report
