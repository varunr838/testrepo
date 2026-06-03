# Ripple — Pre-Commit Impact Mapping

> Before you push, shows every function, service, and team that your change could affect — across the entire codebase.

## What it does

Ripple builds a **call graph + dependency graph** of your repository. When you change a function, it traverses upward to show:

- All **callers** of the changed function
- Affected **API endpoints**
- Downstream **services**

It outputs a diff-style **"impact report"** right in your terminal before the commit lands.

## Installation

```bash
pip install -e ".[dev]"
pre-commit install
```

## Usage

```bash
# Analyse the current directory
ripple check

# Only look at git-staged files
ripple check --staged

# Dump full symbol index as JSON
ripple index > ripple_index.json
```

## Architecture

```
src/ripple/
├── models.py          # FunctionDef, CallSite, ImportEdge, SymbolTable
├── parsers/
│   ├── base.py        # Abstract BaseParser + ParserRegistry
│   ├── python_parser.py
│   └── js_parser.py
├── resolver/
│   ├── resolver.py    # Multi-stage symbol resolution pipeline
│   └── index.py      # Project-wide index builder
└── cli/
    └── main.py        # Typer CLI
```

## Supported Languages

| Language | Functions | Imports | Call Sites |
|----------|-----------|---------|------------|
| Python   | ✓ | ✓ | ✓ |
| JavaScript | ✓ | ✓ | ✓ |
| TypeScript | ✓ | ✓ | ✓ |
