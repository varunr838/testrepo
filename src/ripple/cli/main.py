"""
main.py — Ripple CLI entry point.

Commands
--------
  ripple check [--staged] [PATH]
      Parse + resolve the project, then (in Day 2) traverse the call graph
      to produce an impact report.  In Day 1, just shows the symbol table.

  ripple index [PATH]
      Build the index and dump a JSON symbol table (useful for debugging
      and for the Vite dashboard to consume).

Usage examples (after pip install -e .):
  ripple check
  ripple check --staged          # only analyse git-staged files
  ripple index > ripple_index.json
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from ripple.parsers import make_default_registry
from ripple.resolver import ProjectIndex
from ripple.graph import (
    build_call_graph,
    ImpactTraverser,
    TemporalCouplingAnalyser,
    generate_impact_report,
    parse_git_log,
    get_repo_root,
)
from ripple.coverage import (
    parse_coverage_xml,
    parse_lcov,
    CoverageMapper,
)
from ripple.risk import RiskScorer
from ripple.risk.safety_net import generate_safety_net_report

app = typer.Typer(
    name="ripple",
    help="Pre-commit impact mapping — see what your change affects before you push.",
    add_completion=False,
)
console = Console()
err_console = Console(stderr=True, style="bold red")


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.WARNING
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")


@app.command()
def check(
    path: Path = typer.Argument(
        default=Path("."),
        help="Root of the project to analyse (default: current directory).",
    ),
    staged: bool = typer.Option(
        False, "--staged", help="Only consider git-staged files (Day 2 feature)."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """
    Parse the project and display the discovered symbol table.
    In Day 2, this will show a full impact report for changed files.
    """
    _setup_logging(verbose)

    if not path.exists():
        err_console.print(f"Path does not exist: {path}")
        raise typer.Exit(code=1)

    console.print(f"\n[bold cyan]Ripple[/] — analysing [green]{path.resolve()}[/]\n")

    registry = make_default_registry()
    index = ProjectIndex(root=path, registry=registry)

    with console.status("[bold yellow]Parsing + resolving…"):
        resolver = index.build()

    # ── Summary table ─────────────────────────────────────────────────────────
    fns = resolver.all_functions
    table = Table(title=f"Symbol Table ({len(fns)} functions)")
    table.add_column("Qualified Name", style="cyan", no_wrap=True)
    table.add_column("File", style="green")
    table.add_column("Lines", justify="right")
    table.add_column("Params")
    table.add_column("Method?", justify="center")

    for qn, fn_def in sorted(fns.items()):
        table.add_row(
            qn,
            fn_def.file.name,
            f"{fn_def.line_start}–{fn_def.line_end}",
            ", ".join(fn_def.params) or "—",
            "✓" if fn_def.is_method else "",
        )

    console.print(table)

    # Call site resolution stats
    total_cs = sum(len(t.call_sites) for t in index.symbol_tables)
    resolved_cs = sum(
        1 for t in index.symbol_tables for cs in t.call_sites
        if cs.callee_qualified_name
    )
    console.print(
        f"\n[bold]Call sites:[/] {resolved_cs}/{total_cs} resolved "
        f"({100 * resolved_cs // max(total_cs, 1)}%)"
    )

    # Build call graph and show edge stats
    with console.status("[bold yellow]Building call graph…"):
        graph = build_call_graph(resolver, index.symbol_tables)

    counts = graph.edge_type_counts()
    console.print(
        f"[bold]Call graph:[/] {graph.node_count} nodes, {graph.edge_count} edges "
        f"({counts.get('STATIC_IMPORT', 0)} static, {counts.get('DYNAMIC', 0)} dynamic)"
    )
    console.print(
        "\n[italic]Run [bold]ripple impact <function>[/] to see the blast radius.[/]\n"
    )


@app.command()
def index(
    path: Path = typer.Argument(default=Path("."), help="Project root."),
    output: Path = typer.Option(
        None, "--output", "-o", help="Write JSON to file instead of stdout."
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """
    Build and dump the complete symbol index as JSON.
    Useful for the Vite dashboard or external tooling.
    """
    _setup_logging(verbose)

    registry = make_default_registry()
    proj_index = ProjectIndex(root=path, registry=registry)
    resolver = proj_index.build()

    data = {
        "functions": {
            qn: fn.to_dict() for qn, fn in resolver.all_functions.items()
        },
        "call_sites": [
            {
                "caller": cs.caller_qualified_name,
                "callee_raw": cs.callee_raw,
                "callee_resolved": cs.callee_qualified_name,
                "file": str(cs.file),
                "line": cs.line,
            }
            for t in proj_index.symbol_tables
            for cs in t.call_sites
        ],
    }

    json_str = json.dumps(data, indent=2)

    if output:
        output.write_text(json_str)
        console.print(f"Index written to {output}")
    else:
        sys.stdout.write(json_str)


@app.command()
def impact(
    function: str = typer.Argument(help="Fully-qualified function name to analyse."),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Project root."),
    max_depth: int = typer.Option(6, "--depth", "-d", help="BFS depth limit."),
    direction: str = typer.Option("upward", "--direction", help="upward or downward."),
    temporal: bool = typer.Option(True, "--temporal/--no-temporal", help="Include temporal coupling."),
    json_output: bool = typer.Option(False, "--json", help="Output JSON instead of text."),
    git_days: int = typer.Option(90, "--git-days", help="Days of git history to analyse."),
    coverage_xml: Optional[Path] = typer.Option(None, "--coverage-xml", help="Path to coverage.xml (Python)."),
    lcov: Optional[Path] = typer.Option(None, "--lcov", help="Path to lcov.info (JS/C/Go)."),
    safety_net: Optional[Path] = typer.Option(None, "--safety-net", help="Write test stubs to this file."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """
    Show the blast radius of changing a specific function.

    Example:
        ripple impact payments.processor.PaymentProcessor.charge_card
    """
    _setup_logging(verbose)

    console.print(f"\n[bold cyan]Ripple Impact[/] — analysing [yellow]{function}[/]\n")

    registry = make_default_registry()
    proj_index = ProjectIndex(root=path, registry=registry)

    with console.status("[bold yellow]Parsing + resolving…"):
        resolver = proj_index.build()

    with console.status("[bold yellow]Building call graph…"):
        graph = build_call_graph(resolver, proj_index.symbol_tables)

    # Temporal coupling (optional)
    temporal_result = None
    if temporal:
        repo_root = get_repo_root(path)
        if repo_root:
            try:
                with console.status(f"[bold yellow]Mining git history ({git_days} days)…"):
                    history = parse_git_log(repo_root, days=git_days)
                analyser = TemporalCouplingAnalyser(history, graph)
                temporal_result = analyser.run()
                console.print(
                    f"[dim]Git history: {history.total_commits} commits, "
                    f"{len(temporal_result.hidden_couplings)} hidden couplings[/]"
                )
            except RuntimeError as e:
                console.print(f"[yellow]Warning: temporal coupling skipped: {e}[/]")
        else:
            console.print("[dim]Not a git repo — skipping temporal coupling.[/]")

    # Generate report
    report = generate_impact_report(
        changed_functions=[function],
        graph=graph,
        temporal_result=temporal_result,
        max_depth=max_depth,
        direction=direction,
    )

    # ── Coverage + risk scoring (optional) ────────────────────────────────
    if coverage_xml or lcov:
        coverage_map = {}
        if coverage_xml:
            with console.status("[bold yellow]Parsing coverage.xml…"):
                coverage_map.update(parse_coverage_xml(coverage_xml))
            console.print(f"[dim]coverage.xml: {sum(len(v) for v in coverage_map.values())} functions[/]")
        if lcov:
            with console.status("[bold yellow]Parsing lcov.info…"):
                coverage_map.update(parse_lcov(lcov))
            console.print(f"[dim]lcov.info loaded[/]")

        mapper = CoverageMapper(coverage_map)
        scorer = RiskScorer()

        # Build temporal strength lookup: fn_name → max co_change_strength
        temporal_strengths: dict[str, float] = {}
        if temporal_result:
            for c in temporal_result.all_couplings:
                # Pair coupling → approximate per-function strength
                for fn_entry in [c.file_a, c.file_b]:
                    temporal_strengths[fn_entry] = max(
                        temporal_strengths.get(fn_entry, 0.0), c.strength
                    )

        all_nodes = [
            node
            for t in report.traversal_results
            for node in t.all_nodes
        ]
        for node in all_nodes:
            node_attrs = graph.get_node_attrs(node.qualified_name)
            node_file  = node_attrs.get("file", "")
            cov_tier, cov_info = mapper.lookup(node, graph_file=node_file)
            co_strength = temporal_strengths.get(
                node_file.replace("\\", "/").split("/")[-1], 0.0
            )
            risk = scorer.score(
                node=node,
                coverage_info=cov_info,
                co_change_strength=co_strength,
                graph_node_attrs=node_attrs,
            )
            report.risk_scores[node.qualified_name] = risk

        # Danger-zone summary
        critical_count = sum(
            1 for rs in report.risk_scores.values()
            if rs.tier.value == "CRITICAL"
        )
        if critical_count:
            console.print(f"[bold red]⚡ {critical_count} CRITICAL risk function(s) in blast radius[/]")

        # Optional safety net stubs
        if safety_net:
            sn = generate_safety_net_report(
                list(report.risk_scores.values()),
                fn_lookup=resolver.all_functions,
            )
            safety_net.write_text(sn.to_file_content(), encoding="utf-8")
            console.print(f"[green]Safety net: {sn.total_stubs} test stub(s) written to {safety_net}[/]")

    if json_output:
        sys.stdout.write(report.to_json())
    else:
        console.print(Panel(report.render_text(), border_style="cyan"))


@app.command()
def analyze(
    file: Optional[Path] = typer.Argument(
        default=None,
        help="Target file to analyse (use with --function).",
    ),
    function: Optional[str] = typer.Option(
        None, "--function", "-f", help="Target function name to analyse."
    ),
    path: Path = typer.Option(Path("."), "--path", "-p", help="Project root."),
    max_depth: int = typer.Option(6, "--depth", "-d", help="BFS depth limit."),
    coverage_xml: Optional[Path] = typer.Option(
        None, "--coverage-xml", help="Path to coverage.xml."
    ),
    lcov: Optional[Path] = typer.Option(None, "--lcov", help="Path to lcov.info."),
    safety_net: Optional[Path] = typer.Option(
        None, "--safety-net", help="Write test stubs to this file."
    ),
    staged: bool = typer.Option(False, "--staged", help="Auto-detect from git staged files."),
    ci: bool = typer.Option(False, "--ci", help="CI mode: JSON to stdout, Rich to stderr."),
    fail_on: Optional[str] = typer.Option(
        None, "--fail-on", help="Exit 1 if any risk tier >= this (low|medium|high|critical)."
    ),
    json_output: bool = typer.Option(False, "--json", help="Output JSON instead of Rich."),
    git_days: int = typer.Option(90, "--git-days", help="Days of git history to analyse."),
    no_temporal: bool = typer.Option(False, "--no-temporal", help="Skip temporal coupling."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """
    Full impact analysis with risk scoring, CI integration, and staged-file detection.

    Examples:
        ripple analyze src/app.py --function handle_request
        ripple analyze --staged
        ripple analyze --ci --fail-on high
    """
    from ripple.risk.scorer import RiskTier
    from ripple.cli.git_diff import (
        get_staged_files,
        get_changed_line_ranges,
        find_affected_functions,
    )

    _setup_logging(verbose)

    out = Console(stderr=True) if ci else console

    # ── Determine target functions ────────────────────────────────────────
    registry = make_default_registry()
    proj_index = ProjectIndex(root=path, registry=registry)

    with out.status("[bold yellow]Parsing + resolving…"):
        resolver = proj_index.build()

    changed_functions: list[str] = []

    if staged:
        from ripple.graph import get_repo_root as _get_repo_root

        repo_root = _get_repo_root(path)
        if not repo_root:
            out.print("[yellow]Not a git repository — nothing to analyse.[/]")
            raise typer.Exit(code=0)

        staged_files = get_staged_files(repo_root)
        if not staged_files:
            out.print("[yellow]No staged files found — nothing to analyse.[/]")
            raise typer.Exit(code=0)

        changed_ranges: dict[str, list[tuple[int, int]]] = {}
        for sf in staged_files:
            ranges = get_changed_line_ranges(repo_root, sf)
            if ranges:
                changed_ranges[str(sf.resolve())] = ranges

        changed_functions = find_affected_functions(
            proj_index.symbol_tables, staged_files, changed_ranges
        )
        if not changed_functions:
            out.print("[yellow]No functions overlap the staged changes.[/]")
            raise typer.Exit(code=0)

        out.print(
            f"[bold cyan]Ripple Analyze[/] — {len(changed_functions)} staged function(s)\n"
        )
    elif function:
        changed_functions = [function]
        out.print(f"\n[bold cyan]Ripple Analyze[/] — [yellow]{function}[/]\n")
    else:
        if file and not file.exists():
            err_console.print(f"File does not exist: {file}")
            raise typer.Exit(code=1)
        err_console.print("Specify --function or --staged.")
        raise typer.Exit(code=1)

    # ── Build call graph ──────────────────────────────────────────────────
    with out.status("[bold yellow]Building call graph…"):
        graph = build_call_graph(resolver, proj_index.symbol_tables)

    # ── Temporal coupling ─────────────────────────────────────────────────
    temporal_result = None
    if not no_temporal:
        from ripple.graph import get_repo_root as _get_repo_root2

        repo_root = _get_repo_root2(path)
        if repo_root:
            try:
                with out.status(f"[bold yellow]Mining git history ({git_days} days)…"):
                    history = parse_git_log(repo_root, days=git_days)
                analyser = TemporalCouplingAnalyser(history, graph)
                temporal_result = analyser.run()
            except RuntimeError as e:
                out.print(f"[yellow]Temporal coupling skipped: {e}[/]")

    # ── Generate impact report ────────────────────────────────────────────
    report = generate_impact_report(
        changed_functions=changed_functions,
        graph=graph,
        temporal_result=temporal_result,
        max_depth=max_depth,
    )

    # ── Coverage + risk scoring ───────────────────────────────────────────
    if coverage_xml or lcov:
        coverage_map: dict = {}
        if coverage_xml:
            with out.status("[bold yellow]Parsing coverage.xml…"):
                coverage_map.update(parse_coverage_xml(coverage_xml))
        if lcov:
            with out.status("[bold yellow]Parsing lcov.info…"):
                coverage_map.update(parse_lcov(lcov))

        mapper = CoverageMapper(coverage_map)
        scorer = RiskScorer()

        temporal_strengths: dict[str, float] = {}
        if temporal_result:
            for c in temporal_result.all_couplings:
                for fn_entry in [c.file_a, c.file_b]:
                    temporal_strengths[fn_entry] = max(
                        temporal_strengths.get(fn_entry, 0.0), c.strength
                    )

        all_nodes = [node for t in report.traversal_results for node in t.all_nodes]
        for node in all_nodes:
            node_attrs = graph.get_node_attrs(node.qualified_name)
            node_file = node_attrs.get("file", "")
            cov_tier, cov_info = mapper.lookup(node, graph_file=node_file)
            co_strength = temporal_strengths.get(
                node_file.replace("\\", "/").split("/")[-1], 0.0
            )
            risk = scorer.score(
                node=node,
                coverage_info=cov_info,
                co_change_strength=co_strength,
                graph_node_attrs=node_attrs,
            )
            report.risk_scores[node.qualified_name] = risk

        if safety_net:
            sn = generate_safety_net_report(
                list(report.risk_scores.values()),
                fn_lookup=resolver.all_functions,
            )
            safety_net.write_text(sn.to_file_content(), encoding="utf-8")
            out.print(
                f"[green]Safety net: {sn.total_stubs} test stub(s) written to {safety_net}[/]"
            )

    # ── Output ────────────────────────────────────────────────────────────
    if json_output or ci:
        sys.stdout.write(report.to_json())
        if ci:
            # Also write Rich summary to stderr
            _render_analyze_rich(out, report)
    else:
        _render_analyze_rich(out, report)

    # ── CI exit code ──────────────────────────────────────────────────────
    if fail_on and report.risk_scores:
        tier_order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
        threshold = tier_order.get(fail_on.upper(), -1)
        max_tier = max(
            tier_order.get(rs.tier.value, 0)
            for rs in report.risk_scores.values()
        )
        if max_tier >= threshold >= 0:
            raise typer.Exit(code=1)


def _render_analyze_rich(out: Console, report) -> None:
    """Render the analyse report as Rich panels + table."""
    from ripple.risk.scorer import RiskTier

    # Header
    out.print(
        Panel(
            f"[bold]RIPPLE ANALYSIS[/]\n"
            f"Changed: {len(report.changed_functions)} function(s)  |  "
            f"Affected: {report.total_affected} function(s)\n"
            f"Generated: {report.generated_at}",
            border_style="cyan",
            title="🔍 Impact Report",
        )
    )

    # Blast radius table
    if report.risk_scores:
        table = Table(title="Blast Radius")
        table.add_column("Function", style="cyan", no_wrap=True)
        table.add_column("Depth", justify="right")
        table.add_column("Fan-In", justify="right")
        table.add_column("Coverage", justify="center")
        table.add_column("Risk Score", justify="right")
        table.add_column("Tier", justify="center")

        tier_styles = {
            "LOW": "green",
            "MEDIUM": "yellow",
            "HIGH": "red",
            "CRITICAL": "bold red",
        }

        for qn, rs in sorted(
            report.risk_scores.items(), key=lambda x: x[1].score, reverse=True
        ):
            style = tier_styles.get(rs.tier.value, "white")
            table.add_row(
                qn,
                str(rs.node.depth),
                str(rs.node.fan_in),
                rs.coverage_tier.value,
                f"{rs.score:.3f}",
                f"[{style}]{rs.tier.value}[/{style}]",
            )

        out.print(table)

        # Danger zone
        critical = [rs for rs in report.risk_scores.values() if rs.tier.value == "CRITICAL"]
        if critical:
            danger_lines = []
            for rs in sorted(critical, key=lambda r: r.score, reverse=True)[:10]:
                danger_lines.append(
                    f"⚡ {rs.node.qualified_name}  score={rs.score:.3f}  "
                    f"cov={rs.coverage_tier.value}"
                )
                for exp in rs.explanation[:2]:
                    danger_lines.append(f"   → {exp}")
            out.print(
                Panel(
                    "\n".join(danger_lines),
                    title="🔴 DANGER ZONE",
                    border_style="red",
                )
            )

        # Test gap count
        no_data = sum(
            1
            for rs in report.risk_scores.values()
            if rs.coverage_tier.value in ("UNCOVERED", "NO_DATA")
        )
        if no_data:
            out.print(f"\n[yellow]⚠ {no_data} function(s) with no test coverage data[/]")
    else:
        out.print(Panel(report.render_text(), border_style="cyan"))

    # Temporal couplings
    if report.temporal_result and report.temporal_result.hidden_couplings:
        tc_lines = []
        for c in sorted(
            report.temporal_result.hidden_couplings, key=lambda x: x.strength, reverse=True
        )[:10]:
            bar_len = int(c.strength * 20)
            bar = "█" * bar_len + "░" * (20 - bar_len)
            tc_lines.append(
                f"[{bar}] {c.strength:.2f}  {c.file_a}  ↔  {c.file_b}"
            )
        out.print(
            Panel("\n".join(tc_lines), title="Hidden Temporal Couplings", border_style="yellow")
        )


@app.command()
def serve(
    path: Path = typer.Option(Path("."), "--path", "-p", help="Project root."),
    port: int = typer.Option(8000, "--port", help="Server port."),
    host: str = typer.Option("127.0.0.1", "--host", help="Server host."),
    no_browser: bool = typer.Option(False, "--no-browser", help="Don't open browser."),
    coverage_xml: Optional[Path] = typer.Option(
        None, "--coverage-xml", help="Path to coverage.xml."
    ),
    lcov: Optional[Path] = typer.Option(None, "--lcov", help="Path to lcov.info."),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """
    Start the Ripple dashboard API server.

    Example:
        ripple serve --port 9000
    """
    import webbrowser

    import uvicorn

    from ripple.server.app import create_app as _create_app

    _setup_logging(verbose)

    dashboard_dir = path / "dashboard" / "dist"
    if not dashboard_dir.exists():
        console.print(
            "[yellow]Dashboard assets not found — serving API only.[/]\n"
            "[dim]Build the dashboard first, or use the API endpoints directly.[/]"
        )

    console.print(f"\n[bold cyan]Ripple Server[/] — http://{host}:{port}\n")

    fastapi_app = _create_app(
        project_path=str(path),
        coverage_xml_path=str(coverage_xml) if coverage_xml else None,
        lcov_path=str(lcov) if lcov else None,
    )

    if not no_browser:
        import threading

        threading.Timer(1.5, lambda: webbrowser.open(f"http://{host}:{port}")).start()

    uvicorn.run(fastapi_app, host=host, port=port)


if __name__ == "__main__":
    app()
