/**
 * 前端确定性表达式求值器（Scene DSL 专用，白名单语法子集）。
 *
 * 与后端 `deeptutor/scenes/expression.py` 保持同一套语法/函数白名单：
 * - 运算符：+ - * / % ^（^ 右结合；** 也按 ^ 处理）；一元 +/-
 * - 常量：pi、e
 * - 函数：sin、cos、tan、asin、acos、atan、sqrt、abs、exp、ln、log10、
 *   floor、ceil、sign、min(2)、max(2)
 * - 变量：由调用方声明的白名单（如 x 与参数名）
 *
 * 不使用 eval/Function：tokenize + 递归下降解析 + AST 求值，输入不可信也安全。
 */

export class SceneExpressionError extends Error {}

type Token =
  | { type: "num"; value: number; pos: number }
  | { type: "id"; value: string; pos: number }
  | { type: "op"; value: string; pos: number };

type AstNode =
  | { kind: "num"; value: number }
  | { kind: "var"; name: string }
  | { kind: "unary"; op: "+" | "-"; arg: AstNode }
  | { kind: "binary"; op: string; left: AstNode; right: AstNode }
  | { kind: "call"; name: string; args: AstNode[] };

const CONSTANTS: Record<string, number> = {
  pi: Math.PI,
  e: Math.E,
};

const SINGLE_ARG_FUNCTIONS: Record<string, (x: number) => number> = {
  sin: Math.sin,
  cos: Math.cos,
  tan: Math.tan,
  asin: Math.asin,
  acos: Math.acos,
  atan: Math.atan,
  sqrt: Math.sqrt,
  abs: Math.abs,
  exp: Math.exp,
  ln: Math.log,
  log10: Math.log10,
  floor: Math.floor,
  ceil: Math.ceil,
  sign: Math.sign,
};

const TWO_ARG_FUNCTIONS: Record<string, (a: number, b: number) => number> = {
  min: Math.min,
  max: Math.max,
};

const IDENT_START = /[A-Za-z_]/;
const IDENT_PART = /[A-Za-z0-9_]/;
const NUMBER_RE = /^(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?/;

function tokenize(source: string): Token[] {
  const tokens: Token[] = [];
  let index = 0;
  while (index < source.length) {
    const ch = source[index];
    if (/\s/.test(ch)) {
      index += 1;
      continue;
    }
    if (IDENT_START.test(ch)) {
      let end = index + 1;
      while (end < source.length && IDENT_PART.test(source[end])) end += 1;
      tokens.push({ type: "id", value: source.slice(index, end), pos: index });
      index = end;
      continue;
    }
    const numMatch = NUMBER_RE.exec(source.slice(index));
    if (numMatch && /[0-9.]/.test(ch)) {
      const raw = numMatch[0];
      const value = Number(raw);
      if (!Number.isFinite(value)) {
        throw new SceneExpressionError(`invalid number at ${index}`);
      }
      tokens.push({ type: "num", value, pos: index });
      index += raw.length;
      continue;
    }
    // ** 与 ^ 都视为幂运算（与后端把 ^ 归一化为 ** 的行为一致）。
    if (ch === "*" && source[index + 1] === "*") {
      tokens.push({ type: "op", value: "^", pos: index });
      index += 2;
      continue;
    }
    if ("+-*/%^(),".includes(ch)) {
      tokens.push({ type: "op", value: ch, pos: index });
      index += 1;
      continue;
    }
    throw new SceneExpressionError(`unexpected character '${ch}' at ${index}`);
  }
  return tokens;
}

class Parser {
  private index = 0;

  constructor(
    private readonly tokens: Token[],
    private readonly allowedVariables: ReadonlySet<string>,
  ) {}

  parse(): AstNode {
    if (this.tokens.length === 0) {
      throw new SceneExpressionError("expression is empty");
    }
    const node = this.parseAdditive();
    if (this.index < this.tokens.length) {
      throw new SceneExpressionError("unexpected trailing tokens");
    }
    return node;
  }

  private peekOp(value?: string): Token | undefined {
    const token = this.tokens[this.index];
    if (!token || token.type !== "op") return undefined;
    if (value !== undefined && token.value !== value) return undefined;
    return token;
  }

  private consumeOp(value: string): void {
    const token = this.tokens[this.index];
    if (!token || token.type !== "op" || token.value !== value) {
      throw new SceneExpressionError(`expected '${value}'`);
    }
    this.index += 1;
  }

  private parseAdditive(): AstNode {
    let node = this.parseMultiplicative();
    while (this.peekOp("+") || this.peekOp("-")) {
      const op = (this.tokens[this.index] as { value: string }).value;
      this.index += 1;
      const right = this.parseMultiplicative();
      node = { kind: "binary", op, left: node, right };
    }
    return node;
  }

  private parseMultiplicative(): AstNode {
    let node = this.parseUnary();
    while (this.peekOp("*") || this.peekOp("/") || this.peekOp("%")) {
      const op = (this.tokens[this.index] as { value: string }).value;
      this.index += 1;
      const right = this.parseUnary();
      node = { kind: "binary", op, left: node, right };
    }
    return node;
  }

  private parseUnary(): AstNode {
    if (this.peekOp("+") || this.peekOp("-")) {
      const op = (this.tokens[this.index] as { value: string }).value as "+" | "-";
      this.index += 1;
      return { kind: "unary", op, arg: this.parseUnary() };
    }
    return this.parsePower();
  }

  private parsePower(): AstNode {
    const base = this.parsePrimary();
    if (this.peekOp("^")) {
      this.index += 1;
      // 右侧递归 unary 使 ^ 右结合，并支持 2^-1 这样的负指数。
      const exponent = this.parseUnary();
      return { kind: "binary", op: "^", left: base, right: exponent };
    }
    return base;
  }

  private parsePrimary(): AstNode {
    const token = this.tokens[this.index];
    if (!token) throw new SceneExpressionError("unexpected end of expression");
    if (token.type === "num") {
      this.index += 1;
      return { kind: "num", value: token.value };
    }
    if (token.type === "id") {
      this.index += 1;
      const name = token.value;
      if (this.peekOp("(")) {
        if (!(name in SINGLE_ARG_FUNCTIONS) && !(name in TWO_ARG_FUNCTIONS)) {
          throw new SceneExpressionError(`unknown function: ${name}`);
        }
        this.index += 1;
        const args: AstNode[] = [];
        if (!this.peekOp(")")) {
          args.push(this.parseAdditive());
          while (this.peekOp(",")) {
            this.index += 1;
            args.push(this.parseAdditive());
          }
        }
        this.consumeOp(")");
        const expected = name in TWO_ARG_FUNCTIONS ? 2 : 1;
        if (args.length !== expected) {
          throw new SceneExpressionError(
            `function ${name} expects ${expected} argument(s)`,
          );
        }
        return { kind: "call", name, args };
      }
      if (!this.allowedVariables.has(name) && !(name in CONSTANTS)) {
        throw new SceneExpressionError(`unknown variable: ${name}`);
      }
      return { kind: "var", name };
    }
    if (token.type === "op" && token.value === "(") {
      this.index += 1;
      const inner = this.parseAdditive();
      this.consumeOp(")");
      return inner;
    }
    throw new SceneExpressionError(`unexpected token '${token.value}'`);
  }
}

function evaluateNode(node: AstNode, vars: Readonly<Record<string, number>>): number {
  switch (node.kind) {
    case "num":
      return node.value;
    case "var": {
      if (node.name in vars) return vars[node.name];
      if (node.name in CONSTANTS) return CONSTANTS[node.name];
      throw new SceneExpressionError(`unknown variable: ${node.name}`);
    }
    case "unary": {
      const value = evaluateNode(node.arg, vars);
      return node.op === "-" ? -value : value;
    }
    case "binary": {
      const left = evaluateNode(node.left, vars);
      const right = evaluateNode(node.right, vars);
      switch (node.op) {
        case "+":
          return left + right;
        case "-":
          return left - right;
        case "*":
          return left * right;
        case "/":
          return left / right;
        case "%":
          return left % right;
        case "^":
          return Math.pow(left, right);
        default:
          throw new SceneExpressionError(`unsupported operator: ${node.op}`);
      }
    }
    case "call": {
      const values = node.args.map((arg) => evaluateNode(arg, vars));
      if (node.name in SINGLE_ARG_FUNCTIONS) {
        return SINGLE_ARG_FUNCTIONS[node.name](values[0]);
      }
      return TWO_ARG_FUNCTIONS[node.name](values[0], values[1]);
    }
  }
}

export type CompiledExpression = (vars: Record<string, number>) => number;

// 同一张图每次重绘都要采样数百个点，按 (表达式, 变量表) 缓存 AST 编译结果。
const compileCache = new Map<string, CompiledExpression>();

/** 编译表达式；变量名集合决定哪些标识符被当作变量（其余仅允许常量）。 */
export function compileExpression(
  expression: string,
  variables: readonly string[],
): CompiledExpression {
  const cacheKey = `${expression}\u0000${[...variables].sort().join(",")}`;
  const cached = compileCache.get(cacheKey);
  if (cached) return cached;
  const tokens = tokenize(expression);
  const ast = new Parser(tokens, new Set(variables)).parse();
  const compiled: CompiledExpression = (vars) => evaluateNode(ast, vars);
  compileCache.set(cacheKey, compiled);
  return compiled;
}
