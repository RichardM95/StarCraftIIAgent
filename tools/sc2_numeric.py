"""Finite-domain numeric simulation. Expressions are JSON arrays, never executable code."""
import argparse
from decimal import Decimal, DecimalException, localcontext
from itertools import product
import json
import math
import operator
from pathlib import Path

OPS = {"Add": operator.add, "Multiply": operator.mul, "Subtract": operator.sub,
       "Divide": operator.truediv, "Set": lambda old, new: new,
       "Min": min, "Max": max, "Eq": operator.eq, "Ne": operator.ne,
       "Lt": operator.lt, "Le": operator.le, "Gt": operator.gt, "Ge": operator.ge}


def number(value):
    if isinstance(value, bool) or len(str(value)) > 96:
        raise ValueError("Expected a bounded decimal")
    n = Decimal(str(value))
    if not n.is_finite() or abs(n.as_tuple().exponent) > 128 or abs(n.adjusted()) > 128:
        raise ValueError("Non-finite or excessive decimal")
    return n


def boolean(value):
    if type(value) is not bool:
        raise ValueError("Expected boolean condition")
    return value


def modify(value, operation, operand, levels=1):
    if operation not in ("Set", "Add", "Multiply", "Subtract", "Divide", "Min", "Max"):
        raise ValueError("Unsupported modifier")
    for _ in range(levels):
        value = number(OPS[operation](value, operand))
    return value


def solve(spec):
    try:
        with localcontext() as context:
            context.prec = 34
            return _solve(spec)
    except (DecimalException, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise ValueError(f"Invalid numeric specification: {exc}") from exc


def _solve(spec):
    if not isinstance(spec, dict) or not spec or spec.keys() - {"domains","fields","updates","where","outputs"}:
        raise ValueError("Invalid specification keys")
    domains, fields = spec.get("domains", {}), spec.get("fields", {})
    outputs, updates = spec.get("outputs", {}), spec.get("updates", [])
    if not all(isinstance(d, dict) for d in (domains, fields, outputs)) or not isinstance(updates, list):
        raise ValueError("Expected named fields, domains, outputs and ordered updates")
    if (domains.keys() & fields.keys() or len(domains)+len(fields)+len(outputs) > 128
            or any(not k or len(k)>128 for d in (domains, fields, outputs) for k in d)
            or any(not isinstance(v,list) or not v for v in domains.values())):
        raise ValueError("Invalid names or domains")
    total = math.prod(map(len, domains.values()))
    if total > 4096:
        raise ValueError("Domain exceeds 4096 assignments")
    budget = 250000

    def consume(cost):
        nonlocal budget
        budget -= cost
        if budget < 0:
            raise ValueError("Expression budget exceeded")

    def expr(term, depth=0):
        consume(1)
        if depth > 32:
            raise ValueError("Expression nesting exceeds 32")
        if isinstance(term, str) and term.startswith("$"):
            return env[term[1:]]
        if not isinstance(term, list):
            return term if isinstance(term, bool) else number(term)
        if not term:
            raise ValueError("Empty expression")
        op, *args = term
        def get(i):
            return expr(args[i], depth+1)
        if op == "If" and len(args)==3:
            return get(1) if boolean(get(0)) else get(2)
        if op == "Not" and len(args)==1:
            return not boolean(get(0))
        if op == "Clamp" and len(args)==3:
            n, lo, hi = (number(get(i)) for i in range(3))
            if lo > hi:
                raise ValueError("Reversed bounds")
            return min(max(n, lo), hi)
        if len(args)==2:
            if op == "And":
                return boolean(get(0)) and boolean(get(1))
            if op == "Or":
                return boolean(get(0)) or boolean(get(1))
            if op in OPS:
                result = OPS[op](number(get(0)), number(get(1)))
                return result if isinstance(result,bool) else number(result)
        raise ValueError("Unknown expression or arity")

    solutions = []
    for values in product(*domains.values()):
        env = dict(zip(domains, map(number, values)))
        consume(len(env))
        for key, value in fields.items():
            env[key] = number(expr(value))
        for update in updates:
            if (update.keys() - {"field","op","value","when","levels"} or update["field"] not in fields):
                raise ValueError("Unknown modifier field or option")
            if boolean(expr(update.get("when", True))):
                levels = number(expr(update.get("levels",1)))
                if levels != int(levels) or not 0 <= levels <= 1024:
                    raise ValueError("Invalid level count")
                consume(int(levels))
                key = update["field"]
                env[key] = modify(env[key], update["op"], number(expr(update["value"])), int(levels))
        if boolean(expr(spec.get("where",True))):
            result = {k:expr(v) for k,v in outputs.items()} if outputs else env
            solutions.append(dict(inputs={k:str(env[k]) for k in domains},
                                  outputs={k:str(v) if isinstance(v,Decimal) else v for k,v in result.items()}))
    return dict(evaluated=total, solutions=solutions, precision=34, runtime_verified=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, type=Path)
    parser.add_argument("--ui-language", choices=("zh-CN","en"))
    args = parser.parse_args()
    try:
        print(json.dumps(solve(json.loads(args.spec.read_text(encoding="utf-8-sig"), parse_float=str))))
    except (ValueError,OSError) as error:
        parser.error(str(error))
